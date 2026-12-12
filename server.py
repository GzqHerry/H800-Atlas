import os, json, re, math, time, subprocess, socketserver, threading, csv, ast, shutil
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from collections import Counter
import nas
import grus
import charts
import swan_history
import wandb_runs
import job_artifacts
import training_eta
import task_metadata
import checkpoint_discovery as discovery
from datetime import datetime
from insights import DATASET_ROOTS
from monitor import CK_NAME, lookup_command, cluster, checkpoint_index, checkpoint_detail, checkpoint_groups, number, read_state, scan_checkpoints
H=Path.home(); W=Path('/workspace')/H.name; D=Path('/data')/H.name; S=Path('/scratch')/H.name
ROOTS=[Path(p) for p in discovery.personal_roots(H)]+[Path('/data/share/bodypipeline/runtime-'+H.name)]; SITE=Path(__file__).parent
MOUNTS={'home':H,'workspace':Path('/workspace'),'data':Path('/data'),'nas':Path(nas.NAS_ROOT)}
def safe(value):
    p=Path(value).resolve(strict=True)
    if not any(p==r.resolve() or r.resolve() in p.parents for r in ROOTS): raise PermissionError('超出个人目录范围')
    return p
def tail(p,limit=1048576):
    with p.open('rb') as f:
        f.seek(max(0,f.seek(0,2)-limit));return f.read(limit).decode('utf-8','replace')
def files(q):
    path=safe(q.get('path',str(H))); term=q.get('q','').casefold()
    start=max(0,int(q.get('offset',0))); items=[]
    with os.scandir(path) as entries:
        for e in entries:
            if term not in e.name.casefold():continue
            try:
                st=e.stat(follow_symlinks=False); link=e.is_symlink()
                items.append(dict(name=e.name,path=str(path/e.name),kind='链接' if link else '目录' if e.is_dir(follow_symlinks=False) else '文件',bytes=None if e.is_dir(follow_symlinks=False) else st.st_size,mtime=int(st.st_mtime),directory=e.is_dir(),target=os.readlink(e.path) if link else ''))
            except OSError: continue
    items.sort(key=lambda e:(not e['directory'],e['name'].casefold()))
    return dict(path=str(path),items=items[start:start+120],total=len(items),roots=[str(p) for p in ROOTS if p.is_dir()])
def command(args):
    return subprocess.run(args,capture_output=True,text=True,timeout=10,check=True).stdout

def training_results():
    results={}
    for submission in (H/'training_launches').glob('*/submission.json'):
        launch=read_state(submission,safe)
        job=str(launch.get('job_id',''))
        out=launch.get('output_dir')
        if not job or not isinstance(out,str) or not Path(out).is_absolute():continue
        status=read_state(Path(out)/'allocation_guard/status.json',safe)
        if str(status.get('job_id'))==job:
            results[job]=status.get('phase')
        else:
            completion=read_state(Path(out)/'completion.json',safe)
            if str(completion.get('job_id'))==job and type(completion.get('exit_code')) is int:
                results[job]='holding_after_failure' if completion['exit_code'] else 'holding_after_success'
    return results

def jobs():
    cols='JobID,JobName%200,State,ExitCode,Elapsed,NodeList,Start,End,Submit,AllocTRES,TimelimitRaw,WorkDir,SubmitLine'
    args=['sacct','-u',H.name,'-S','2000-01-01','-X','-n','-P','-o',cols]
    fields=['id','name','state','exit','elapsed','node','start','end','submit','allocation','limitMinutes','workdir','submitLine']
    rows=[]
    for line in command(args).splitlines():
        values=line.split('|',len(fields)-1)
        if len(values)==len(fields) and re.match(r'^\d',values[0]):
            rows.append(dict(zip(fields,values)))
    try:
        queue=command(['squeue','--me','-h','-o','%i|%T|%R|%S|%b|%j|%M|%N|%V'])
        active={}
        for line in queue.splitlines():
            jid,state,reason,start,gpu,name,elapsed,node,submit=line.split('|',8)
            active[jid]=dict(id=jid,name=name,state=state,elapsed=elapsed,node=node,submit=submit,
                             reason=reason,estimate=start,requested=gpu)
        accounted={row['id'] for row in rows}
        for row in rows:
            row.update(active.get(row['id'],{}))
        rows.extend(v for k,v in active.items() if k not in accounted)
    except (OSError,subprocess.SubprocessError,ValueError):pass
    outcomes=training_results()
    recent=time.time()-7*86400
    for row in rows:
        if row['id'] in outcomes:row['trainingPhase']=outcomes[row['id']]
        for key in ('submit','start','end','estimate'):
            try:row[key+'Ts']=int(datetime.fromisoformat(row[key]).timestamp())
            except (KeyError,ValueError,OverflowError):row[key+'Ts']=None
        workdir,submit=row.pop('workdir',''),row.pop('submitLine','')
        if (submit and row['startTs'] and (row['endTs'] is None or row['endTs']>=recent)
                and 'gres/gpu' in row.get('allocation','')):
            row['launchLabels']=charts.launch_labels(submit,workdir,row['submitTs'],safe)
    rows.sort(key=lambda j:int(re.match(r'\d+',j['id'])[0]),reverse=True);return rows
# Keep units and the actual logged horizontal coordinate with each independent series.
RUN_METRICS={
    'loss':'训练损失', 'learning_rate':'学习率', 'grad_norm':'梯度范数',
    'seconds_per_step':'每步耗时（秒）', 'action_loss':'动作损失', 'loss_rlt':'RLT 损失',
    'eval_loss':'验证损失', 'eval_accuracy':'验证准确率', 'loss_vla':'VLA 损失',
    'total_loss':'总损失', 'loss_rel_valid':'有效动作损失', 'loss_rel_pad':'填充部分损失',
    'train_samples_per_second':'训练吞吐（样本/秒）'
}
PROGRESS=re.compile(r'(\d+)\s*/\s*(\d+)\s*\[([^\]]*)\]')
SPEED=re.compile(r'(\d+(?:\.\d+)?)\s*(s/it|it/s)')
LOG_ERRORS={'Watchdog caught collective operation timeout':'NCCL 集合通信超时',
            'Invalid access of peer GPU memory':'CUDA 对端显存访问异常',
            'CUDA out of memory':'CUDA 显存不足','Disk quota exceeded':'存储配额写入失败'}

# Link by the run-specific path printed by this Slurm job, never by latest-run.
history_cache={}
# Track byte boundaries in append-only Slurm output. Metrics still read a bounded tail.
log_indexes={}
attempt_event=re.compile(rb'(?:^|[\r\n])(?:ALLOCATION_GUARD starting attempt (\d+)|ALLOCATION_GUARD attempt (\d+) exited (-?\d+)[^\r\n]*|wandb: Run data is saved locally in (/[^\r\n]+/run-[\w-]+)|Output dir:\s*([^\r\n]+))(?=[\r\n])')

def log_events(path):
    stat=path.stat()
    state=log_indexes.get(path)
    if not state or state['inode']!=stat.st_ino or stat.st_size<state['end'] or (stat.st_size==state['end'] and stat.st_mtime_ns!=state['mtime']):
        state=dict(inode=stat.st_ino,end=0,carry=b'',events=[],wandb={},swan={},swan_tail=b'',mtime=0)
        if len(log_indexes)>=32:log_indexes.pop(next(iter(log_indexes)))
        log_indexes[path]=state
    if stat.st_size==state['end']:return state['events']
    with path.open('rb') as f:
        f.seek(state['end'])
        while f.tell()<stat.st_size:
            base=f.tell()-len(state['carry'])
            chunk=f.read(min(524288,stat.st_size-f.tell()))
            if not chunk:break
            data=state['carry']+chunk
            swan_data=state['swan_tail']+chunk
            for at,name in swan_history.announcements(swan_data,f.tell()-len(swan_data)):
                state['swan'][at]=name
            state['swan_tail']=swan_data[-4096:]
            for m in attempt_event.finditer(data):
                args=tuple(v.decode('utf8','replace') if v else None for v in m.groups())
                state['events'].append((base+m.start(),*args))
            last=max(data.rfind(b'\r'),data.rfind(b'\n'))
            if last>=0:
                for marker in re.finditer(rb'wandb:[^\r\n]*',data[:last]):
                    for hint in wandb_runs.markers(marker[0]):
                        state['wandb'][base+marker.start()]=hint
            state['carry']=data[max(last,len(data)-8192,0):]
        state['end']=f.tell()
    state['mtime']=stat.st_mtime_ns
    return state['events']

def attempt_logs(paths,job):
    events={p:log_events(p) for p in paths}
    starts={int(n) for rows in events.values() for _,n,_,_,_,_ in rows if n}
    exits={int(n):int(code) for rows in events.values() for _,_,n,code,_,_ in rows if n}
    current=max(starts,default=0)
    phase='training' if current else None
    folders=[Path(out.strip()) for rows in events.values() for _,_,_,_,_,out in rows if out]
    guard=None
    for folder in reversed(folders):
        try:
            location=safe(folder/'allocation_guard/status.json')
            status=json.loads(location.read_text())
            if str(status.get('job_id'))==job and int(status['attempt'])>=current:
                current=int(status['attempt']);phase=status['phase'];guard=location.parent
                break
        except (OSError,ValueError,TypeError,KeyError):continue
    if current in exits:phase='holding_after_failure' if exits[current] else 'holding_after_success'
    runs=list(dict.fromkeys(Path(run) for rows in events.values() for _,_,_,_,run,_ in rows if run))
    run=runs[-1] if runs else None
    if current>1 and run:
        # A restart can fail before W&B initializes. Do not inherit its predecessor.
        try:
            boundary=safe(guard/f'restart.consumed.{current-1}').stat().st_mtime if guard else None
            meta=json.loads(safe(run/'files/wandb-metadata.json').read_text())
            if boundary is not None:
                if datetime.fromisoformat(meta['startedAt'].replace('Z','+00:00')).timestamp()<boundary:run=None
            elif len(runs)!=current:run=None
        except (OSError,ValueError,KeyError,TypeError):
            if len(runs)!=current:run=None
    offsets={}
    for p,rows in events.items():
        marks=[at for at,n,_,_,_,_ in rows if n and int(n)==current]
        run_marks=[at for at,_,_,_,name,_ in rows if name and Path(name)==run]
        if marks:offsets[p]=marks[-1]
        elif run_marks:offsets[p]=run_marks[-1]
        elif current<=1 and len(runs)<=1:offsets[p]=0
    if run and (len(runs)>1 or current>1) and not any(p.suffix=='.out' for p in offsets):
        try:offsets[safe(run/'files/output.log')]=0
        except OSError:pass
    attempt=dict(number=current,phase=phase,exitCode=exits.get(current),run=run.name.rsplit('-',1)[-1] if run else None,
                 previous=[dict(number=n,code=c) for n,c in sorted(exits.items()) if n<current])
    return offsets,run,attempt

def job_history(folder,job):
    if not folder:return {},None
    try:
        folder=safe(folder)
        runid=folder.name.rsplit('-',1)[-1]
        path=safe(folder/('run-'+runid+'.wandb'))
        if wandb_runs.identity(folder,safe) not in ('',job):return {},None
        stat=path.stat()
        state=history_cache.get(path)
        if not state or state['inode']!=stat.st_ino or stat.st_size<state['size']:
            state=dict(inode=stat.st_ino,size=-1,offset=0,metrics={})
            if len(history_cache)>=4:history_cache.pop(next(iter(history_cache)))
            history_cache[path]=state
        if state['size']!=stat.st_size:
            python=wandb_runs.READER
            if not python.exists():return {},None
            result=subprocess.run([str(python),'-I','-B',str(SITE/'wandb_history.py'),str(path),
                                   str(state['offset'])],capture_output=True,timeout=25,check=True)
            offset,rows=json.loads(result.stdout)
            for step,row in rows:
                for key,value in row.items():state['metrics'].setdefault(key,{})[step]=value
            state.update(offset=offset,size=stat.st_size)
        return state['metrics'],str(path)
    except (ValueError,OSError,subprocess.SubprocessError):
        return {},None

def swan_run(offsets):
    for path, start in offsets.items():
        markers=log_indexes.get(path,{}).get('swan',{})
        current=[at for at in markers if at>=start]
        if current:
            folder=Path(markers[max(current)])
            run_id=folder.name.rsplit('-',1)[-1]
            folders=[folder]
            # Some containers mount the user's workspace directly at /workspace.
            for root in (W,D,S):
                if folder.is_relative_to(root.parent) and not folder.is_relative_to(root):
                    folders.append(root/folder.relative_to(root.parent))
            for candidate in folders:
                try:
                    store=safe(candidate/f'run-{run_id}.swanlab')
                    return run_id,swan_history.history(store),str(store)
                except (OSError,ValueError,RuntimeError):
                    continue
            return run_id,{},None
    return None,{},None

EPOCH_STEPS = re.compile(r'''(?i)["']?(?:steps_per_epoch|steps per epoch)["']?\s*[:=]\s*([1-9]\d*)\b''')

def epoch_scale(progress, steps_per_epoch, paired):
    if not progress:
        return
    estimated = False
    if not steps_per_epoch:
        # Fractional logged epochs may be rounded. Require two agreeing
        # step/epoch pairs before extrapolating a full training schedule.
        samples = sorted((s,e) for s,e in paired.items() if s>0 and e>=0.1 and e%1)
        if len(samples)<2:
            return
        first, last = samples[(len(samples)-1)//2], samples[-1]
        rate = last[0]/last[1]
        if first[0]>=last[0] or first[1]>=last[1] or abs(first[0]/first[1]-rate)>0.03*rate:
            return
        steps_per_epoch = max(1,round(rate))
        estimated = True
    progress.update(stepsPerEpoch=steps_per_epoch,epochEstimated=estimated)

def openpi_export(paths,job):
    # The bootstrap log and attempts/<Slurm ID> belong to the same launch.
    # A project can also contain older, unscoped status files.
    for log in paths:
        folder=log.parent/'attempts'/job
        try:
            path=safe(folder/'status/rank0-metrics.jsonl')
        except (OSError,ValueError):
            continue
        return path,folder
    return None,None


openpi_cache={}
OPENPI_LABELS={'param_norm':'参数范数','rlt_reconstruction_loss':'RLT 重建损失','velocity_loss':'速度损失'}

def openpi_history(path):
    # rsync may atomically replace the file. Never carry an offset across inodes.
    with path.open('rb') as stream:
        st=os.fstat(stream.fileno())
        state=openpi_cache.get(path)
        if (not state or state['inode']!=st.st_ino or st.st_size<state['size']
                or (st.st_size==state['size'] and st.st_mtime_ns!=state['mtime'])):
            if len(openpi_cache)>=4:openpi_cache.pop(next(iter(openpi_cache)))
            state=dict(inode=st.st_ino,offset=0,values={})
            openpi_cache[path]=state
        state.update(size=st.st_size,mtime=st.st_mtime_ns)
        stream.seek(state['offset'])
        for line in stream:
            if not line.endswith(b'\n'):break
            state['offset']=stream.tell()
            try:row=json.loads(line)
            except (ValueError,UnicodeError):continue
            if not isinstance(row,dict):continue
            step=row.get('step')
            if type(step)!=int or step<0 or not isinstance(row.get('metrics'),dict):continue
            for key,val in row['metrics'].items():
                if key not in RUN_METRICS and key not in OPENPI_LABELS and not re.fullmatch(r'joint_action_loss/[a-zA-Z0-9_/.-]{1,80}',key):continue
                if number(val) is not None:state['values'].setdefault(key,{})[step]=val
        return state['values']


def read_run_metrics(offsets, focus=None, history=None, swan=None, openpi=None, artifacts=None):
    history=history or {}
    series={}
    evidence=[]
    progress=None
    latest_epoch=None
    steps_per_epoch=None
    paired={}
    truncated=False
    for p,offset in offsets.items():
        size=max(0,p.stat().st_size-offset)
        truncated |= size>2000000
        with p.open('rb') as f:
            f.seek(offset+max(0,size-2000000));text=f.read(min(size,2000000)).decode('utf8','replace')
            if size>2000000:
                f.seek(offset)
                head=f.read(min(size,131072)).decode('utf8','replace')
            else:
                head=''
        for match in EPOCH_STEPS.finditer(head+'\n'+text):
            steps_per_epoch=int(match[1])
        if size>2000000:text=re.sub(r'^[^\r\n]*','',text,count=1)
        for line in text.splitlines():
            for marker,label in LOG_ERRORS.items():
                if marker in line and label not in evidence:evidence.append(label)
            match=PROGRESS.search(line)
            if match:
                step,total=map(int,match.group(1,2))
                if total and 0<=step<=total:
                    progress=dict(step=step,total=total)
                    speed=SPEED.search(match[3])
                    if speed and float(speed[1])>0:
                        value=float(speed[1]) if speed[2]=='s/it' else 1/float(speed[1])
                        series.setdefault(('seconds_per_step','step'),{})[step]=value
            start,end=line.find('{'),line.rfind('}')
            if start<0 or end<=start or end-start>16000:continue
            raw=line[start:end+1]
            try:
                try:row=json.loads(raw)
                except ValueError:row=ast.literal_eval(raw)
            except (ValueError,SyntaxError,RecursionError):continue
            if not isinstance(row,dict):continue
            step=number(row.get('global_step',row.get('step')))
            epoch=number(row.get('epoch'))
            if epoch is not None:latest_epoch=epoch
            if epoch is not None and step is not None:paired[step]=epoch
            axis='step' if step is not None else 'epoch' if epoch is not None else 'sample'
            x=step if step is not None else epoch
            for key in RUN_METRICS:
                value=number(row.get(key))
                if value is None:continue
                points=series.setdefault((key,axis),{} if axis=='step' else [])
                if axis=='step':points[x]=value
                else:points.append((x if x is not None else len(points)+1,value))
    sources={}
    labels=dict(RUN_METRICS)
    for key, values in (artifacts or {}).items():
        tracker, _, tag = key.partition('/')
        label = tag
        for suffix, title in (('Environment/reward', '环境奖励'), ('env/reward', '环境奖励'),
                              ('Evaluation/reward', '评估奖励'), ('eval/reward', '评估奖励')):
            if tag == suffix or tag.endswith('/' + suffix):
                label = title + ' · ' + tracker
                break
        labels[key] = label
        sources[key] = tracker
        series[(key, 'step')] = values
    for key,values in (openpi or {}).items():
        labels[key]=labels.get(key,OPENPI_LABELS.get(key,key))
        series[(key,'step')]=dict(values)
        sources[key]='OpenPI · rank 0'
    for key,values in (swan or {}).items():
        short=key.removeprefix('train/')
        label={'lr':'学习率','accuracy':'训练准确率','accuracy_neighbor':'邻近准确率','time/step':'每步耗时（秒）'}.get(short)
        labels[key]=label or RUN_METRICS.get(short,key)
        series[(key,'step')]=values
        sources[key]='SwanLab · step'
    for key,values in history.items():
        if values:
            if key!='epoch':labels.setdefault(key,key)
            for axis in ('epoch','sample'):
                series.pop((key,axis),None)
            series.setdefault((key,'step'),{}).update(values)
            sources[key]='W&B · step'
    metrics=[]
    expanded=None
    for key,label in labels.items():
        for axis in ('step','epoch','sample'):
            data=series.get((key,axis))
            if not data:continue
            points=sorted(data.items()) if isinstance(data,dict) else data
            # Rounded epochs can collapse distinct measurements onto one x pixel.
            if axis=='epoch' and any(a[0]>=b[0] for a,b in zip(points,points[1:])):
                axis='sample'
                points=[(i,v) for i,(_,v) in enumerate(points,1)]
            source=sources.get(key,'作业日志') if axis=='step' else '作业日志'
            if focus==(key,axis):
                expanded=dict(key=key,label=label,axis=axis,source=source,points=points)
            sampled=points[::max(1,math.ceil(len(points)/700))]
            if sampled[-1]!=points[-1]:sampled.append(points[-1])
            metrics.append(dict(key=key,label=label,axis=axis,source=source,points=sampled))
    paired.update(history.get('epoch',{}))
    if paired:
        latest_epoch=paired[max(paired)]
    epoch_scale(progress,steps_per_epoch,paired)
    return dict(metrics=metrics,expanded=expanded,progress=progress,epoch=latest_epoch,evidence=evidence,truncated=truncated)

def personal_job(job):
    if not isinstance(job,str) or not re.fullmatch(r'[0-9]+(?:_[0-9]+)?',job):raise ValueError('作业号无效')
    raw=command(['sacct','-u',H.name,'-j',job,'-X','-n','-P','-o','JobID,JobName%200,State,ExitCode,Elapsed,WorkDir,StdOut,StdErr'])
    rows=[r.split('|') for r in raw.splitlines() if r.split('|')[0]==job]
    if rows:
        _,name,state,code,elapsed,workdir,*paths=rows[0]
    else:
        live=command(['squeue','--me','-j',job,'-h','-o','%i|%j|%T|%M|%o'])
        row=next((s.split('|',4) for s in live.splitlines() if s.split('|',1)[0]==job),None)
        if not row:raise ValueError('未找到个人作业')
        _,name,state,elapsed,_=row
        fields=command(['scontrol','show','job','-o',job])
        workdir=next(iter(re.findall(r'\bWorkDir=(\S+)',fields)),'')
        paths=re.findall(r'\bStd(?:Out|Err)=(\S+)',fields)
        code=''
    return name,state,code,elapsed,workdir,paths

def detail(job,focus=None):
    name,state,code,elapsed,workdir,paths=personal_job(job)
    matches=[]
    candidates=[s.replace('%j',job).replace('%x',name).replace('%A',job.split('_')[0]).replace('%a',job.split('_')[-1]) for s in paths if s]
    for ext in ('out','err'):
        candidates.extend((H/'training_launches').glob('*/logs/*-'+job+'.'+ext))
    for s in candidates:
        try:
            p=safe(s)
            if p.is_file() and p not in matches:matches.append(p)
        except (OSError,ValueError):pass
    offsets,folder,attempt=attempt_logs(matches,job)
    discovery=''
    bases=[Path(workdir)] if Path(workdir).is_absolute() else []
    bases.extend(p.parent for p in matches)
    hints=[hint for p,offset in offsets.items()
           for pos,hint in log_indexes.get(p,{}).get('wandb',{}).items() if pos>=offset]
    # Guarded restarts must retain the existing attempt boundary check.
    if attempt['number']>1:
        if folder:hints=[str(folder)]
        else:
            hints=[]
            for p in matches:
                marks=[at for at,n,*_ in log_indexes[p]['events'] if n and int(n)==attempt['number']]
                if marks:hints.extend(v for at,v in log_indexes[p]['wandb'].items() if at>=marks[-1])
    elif folder and not hints:hints=[str(folder)]
    auxiliary=bool(re.search(r'(?:^|[-_])(?:wandb[-_]sync|sync[-_]network[-_]check)$',name,re.I))
    choices=[]
    try:saved=json.loads(wandb_runs.binding_file(H,job).read_text())
    except (OSError,ValueError):saved=None
    if saved:
        try:
            folder=wandb_runs.validate_path(saved,job,safe)
            discovery='使用为此作业保存的 W&B run。'
        except (OSError,ValueError,RuntimeError):
            folder=None
            discovery='已关联的 W&B run 暂不可读，可以更改关联。'
    elif not auxiliary:
        folder,discovery,choices=wandb_runs.resolve(job,hints,bases,[H,W,D,S],safe,allow_index=attempt['number']<=1)
    else:folder=None
    attempt['run']=folder.name.rsplit('-',1)[-1] if folder else None
    if folder:attempt['tracker']='W&B'
    history,history_path=job_history(folder,job)
    swan_id,swan,swan_path=swan_run(offsets)
    if swan_id and not saved:
        attempt.update(run=swan_id,tracker='SwanLab')
    export,export_dir=openpi_export(matches,job)
    openpi={}
    if export:
        try:openpi=openpi_history(export)
        except OSError:pass
    artifacts, artifact_paths, artifact_errors = job_artifacts.collect(job, bases, safe, attempt['number'])
    result=read_run_metrics(offsets,focus,history,swan,openpi,artifacts)
    if artifacts and not choices and not saved and not folder:
        discovery='已读取按作业号匹配的训练指标，也可另外关联 W&B。'
    if saved or (not auxiliary and not folder and not swan_id):
        result['wandbLink']=dict(saved=saved,candidates=choices,note=discovery)
    if openpi and not result['progress']:
        config=read_state(export_dir/'training-config.json',safe)
        status=read_state(export_dir/'status/rank0-status.json',safe)
        total=config.get('num_train_steps')
        step=max(max(values) for values in openpi.values())
        updates=status.get('completed_updates')
        if type(updates)==int and type(total)==int and updates<=total:step=max(step,updates)
        if type(total)==int and 0<=step<=total and total>0:
            result['progress']=dict(step=step,total=total)
            per_epoch=config.get('steps_per_epoch')
            if type(per_epoch)==int and per_epoch>0:epoch_scale(result['progress'],per_epoch,{})
    if state=='RUNNING':
        try:
            f=training_eta.job_records(job).get(job)
            if f and training_eta.account(f)[1]==os.getuid():
                result['trainingEta']=training_eta.estimate(job,f,H.name,os.getuid(),int(time.time()),training_eta.known_progress)
        except (OSError,ValueError,KeyError,subprocess.SubprocessError):pass
    evidence=result.pop('evidence')
    summary=f'作业 {job} · {state} · 运行 {elapsed}'
    if code and state not in ('RUNNING','PENDING','COMPLETING','CONFIGURING'):summary+=f' · 退出码 {code}'
    if evidence:summary+=' · '+'、'.join(evidence)
    loss=next((m['points'] for m in result['metrics'] if m['key']=='loss' and m['axis']=='epoch'),[])
    source=[str(p) for p in offsets]+([history_path] if history_path and history else [])
    source.extend(artifact_paths)
    note='各日志仅取末尾 2 MB。' if result['truncated'] else '读取当前作业的标准输出与错误日志。'
    if discovery:note+=' '+discovery
    if artifact_paths:note+=' TensorBoard 和 metrics.log 曲线各自沿用原始 step。'
    if artifact_errors:note+=' 暂未能读取指标文件：'+'、'.join(artifact_errors)+'。'
    if folder and not history:note+=' 已定位 run，暂未读到可绘制的本地标量。'
    if openpi:
        source.append(str(export))
        note+=' OpenPI 曲线取自该作业单独导出的 rank 0 原始标量。'
    if not result['metrics'] and re.search(r'(?:^|[-_])(?:wandb[-_]sync|sync[-_]network[-_]check)$',name,re.I):
        result['emptyReason']='这是 W&B 同步或连通性检查作业。请在左侧选择启动训练的作业查看曲线。'
    if swan_path:
        source.append(swan_path)
        note+=' SwanLab 指标取自该实验已写入的标量记录。'
    elif swan_id:
        note+=' 已识别 SwanLab 实验，尚未读到支持的本地记录。'
    return dict(result,summary=summary,attempt=attempt,points=loss,source=source,sampled=int(time.time()),note=note)

def profile_inventory():
    groups=checkpoint_index(H)
    return dict(checkpoints=sum(g['count'] for g in groups),tasks=len(groups),stamp=int(time.time()))

def assets():
    inv=H/'nas-archive-20261112/inventory.json'; ck=[]
    if inv.exists():
        d=json.loads(inv.read_text())['checkpoint_dirs']
        for p,v in d.items():
            if re.fullmatch(r'(checkpoint-\d+|global_step_\d+|\d+)',Path(p).name):
                ck.append(dict(name=Path(p).name,path=p,bytes=v[1],present=Path(p).is_dir()))
    archive=S/'nas-archive-20261112/events.jsonl'
    return dict(ck=ck,stamp=int(inv.stat().st_mtime) if inv.exists() else None,archive=[json.loads(i) for i in tail(archive,50000).splitlines()[-2:] if i.startswith('{')] if archive.exists() else [])
size_lock=threading.Lock()
size_cache={}
def measure(q):
    p=Path(q.get('path','')).resolve(strict=True)
    if not any(r in p.parents for r in DATASET_ROOTS):p=safe(p)
    if p in ROOTS or not p.is_dir(): raise ValueError('Choose an asset directory')
    now=time.time()
    if p in size_cache and now-size_cache[p]['stamp']<3600:return size_cache[p]
    if not size_lock.acquire(False):return dict(bytes=None,note='另一项统计正在进行，请稍后重试')
    try:
        out=subprocess.run(['nice','-n','15','du','-sx','-B1','--',str(p)],capture_output=True,text=True,timeout=12,check=True)
        result=dict(bytes=int(out.stdout.split()[0]),stamp=int(now),note='目录实际占用，统计结果缓存一小时')
        size_cache[p]=result
        return result
    except (subprocess.SubprocessError,OSError):return dict(bytes=None,note='扫描超时或部分目录不可读')
    finally:size_lock.release()
HOME_QUOTA_BYTES = 30 * 1024**3

def home_capacity():
    used = None
    try:
        # This H800 NFS export reports recursive logical bytes in directory st_size.
        # Ordinary Linux directories do not, so only use it on the verified export.
        with open('/proc/self/mountinfo') as mounts:
            for line in mounts:
                mount, fs = line.rstrip().split(' - ', 1)
                if mount.split()[4] == str(H.parent) and fs.split()[:2] == ['nfs4', '1.1.1.253:/home']:
                    used = H.stat().st_size
                    break
    except OSError:
        pass
    free = max(0, HOME_QUOTA_BYTES - used) if used is not None else None
    return dict(name='home', scope='personal', total=HOME_QUOTA_BYTES, used=used, free=free)

def overview():
    mounts=[]
    for k,p in MOUNTS.items():
        if k == 'home':
            mounts.append(home_capacity())
            continue
        label='NAS' if k=='nas' else '/'+k
        try:
            if not p.is_mount():raise OSError('存储卷未挂载')
            u=shutil.disk_usage(p)
            mounts.append(dict(name=k,label=label,path=str(p),used=u.used,total=u.total,free=u.free))
        except OSError:
            mounts.append(dict(name=k,label=label,path=str(p),used=None,total=None,free=None,note='未挂载或无法读取'))
    return dict(mounts=mounts,stamp=int(time.time()),user=H.name,home=str(H),checkpointUploadEnabled=nas.enabled() or nas.stores()["NAS-Orion"]["available"],roots=[str(p) for p in ROOTS if p.is_dir()],host=os.uname().nodename,zone=time.strftime('%Z'))
def training_group(path):
    return str(discovery.training_root(path))


def checkpoint_read_safe(value):
    try:
        return safe(value)
    except PermissionError:
        p=Path(value).resolve(strict=True)
        for row in discovery.snapshot(H)['items']:
            root=Path(row['path'])
            if p==root or root in p.parents or (p.parent in (root.parent,Path(row['group'])) and p.name in discovery.CONFIGS):
                return p
        raise PermissionError('未登记的训练元数据路径')


def merge_checkpoint_locations(rows, grus_copies, tianji_copies, jobs, agx_copies=()):
    from collections import defaultdict
    names, task_keys = defaultdict(set), {}
    by_source, by_step = {}, {}
    receipts = defaultdict(set)
    uploads = defaultdict(set)
    for job in jobs:
        if not job.get('verified') or job.get('state') != '完成' or not job.get('destination'):
            continue
        if job.get('action') not in ('upload-tianji','upload-grus','upload-agx'):
            continue
        source = Path(job['source'])
        if not any(root in source.parents for root in ROOTS):
            continue
        uploads[job['destination']].add(str(source))
        if job.get('grusSource'):
            receipts[(job['grusSource'],job.get('grusPayload'),job['destination'])].add(job.get('grusStamp'))
    # Prefer a present H800 path as the actionable row. Keep additional paths as replicas.
    local_rows = sorted(rows.values(), key=lambda r:(not r['present'],r.get('localStore')=='NAS',bool(r.get('originEvidence') and Path(r['group']) not in Path(r['path']).parents),not r.get('transferable',True),r['path']))
    original_sources = {}
    run_groups = {}
    for local in local_rows:
        path = Path(local['path'])
        group = local.get('group') or training_group(path)
        if local.get('runId'):
            group = run_groups.setdefault((local.get('runOwner',H.name),local['runId']),group)
        step = local.get('step',discovery.step_of(path))
        key = step if step is not None else path.name
        if local.get('kind')=='file' and step is None:key=path.name
        index = group, key
        row = by_step.setdefault(index, local)
        row.setdefault('step',step)
        if row is not local:
            if local['present']:
                row.setdefault('otherLocal', []).append(dict(path=str(path), bytes=local['bytes'],store=local.get('localStore','H800'),format=local.get('format'),kind=local.get('kind')))
            row['copies'].extend(local['copies'])
            row['updated'] = max(row['updated'],local['updated'])
            del rows[str(path)]
        row['group'] = group
        names[Path(group).name].add(group)
        task_key, source_key = grus.source_keys(path)
        task_keys[task_key] = group
        by_source[source_key] = row
        original_sources[str(path)] = row
        if row is local:
            row['grusTask'] = grus.deployment_task(path)

    aliases = defaultdict(set)
    for copy in grus_copies:
        group = task_keys.get(copy.get('taskKey'))
        if group:
            aliases[group].add(Path(copy.get('package',copy['destination'])).parent.name)
    for row in rows.values():
        known = aliases[row['group']]
        if known:
            row['grusTask'] = next(iter(known)) if len(known)==1 else ''

    for store, copies in [('grus', grus_copies), ('tianji', tianji_copies), ('agx', agx_copies)]:
        root = Path({'grus':'/mnt/data0/arx_ckpts','tianji':'/WD/tianji/models','agx':'/home/agilex/ckpts'}[store])
        for copy in copies:
            dst = Path(copy['destination'])
            package = Path(copy.get('package',str(dst)))
            step = discovery.step_of(dst)
            step_key = step if step is not None else dst.name
            row = by_source.get(copy.get('sourceKey'))
            group = task_keys.get(copy.get('taskKey'))
            sources = uploads.get(str(dst), set())
            if row is None and not group and len(sources)==1 and not copy.get('hasSourceRecord') and not copy.get('taskKey'):
                source = Path(next(iter(sources)))
                row = original_sources.get(str(source))
                group = training_group(source)
            if row:
                group = row['group']
            if not group:
                group = str(package if package.parent==root else package.parent)
            if row is None:
                row = by_step.get((group,step_key))
            if row is None:
                path = str(dst)
                row = dict(path=path,group=group,name=dst.name,step=step,present=False,bytes=copy['bytes'],
                           updated=copy['updated'],copies=[],format=copy.get('format'),kind=copy.get('artifactKind'))
                if names[dst.parent.name] and not copy.get('sourceKey') and not copy.get('taskKey'):
                    row['attribution']='unconfirmed'
                by_step[group,step_key] = rows[path] = row
            verified = False
            if copy.get('sourceKey') and row is by_source.get(copy['sourceKey']) and grus.source_keys(Path(row['path']))[1]==copy['sourceKey']:
                verified = True
                if row['present']:
                    try:
                        stamp = grus.source_stamp(grus.payload_files(Path(row['path']),copy.get('payloadMode','inference'))[0])
                        verified = stamp==copy['sourceStamp'] or stamp in receipts[(copy['sourceKey'],copy['payload'],str(dst))]
                    except (OSError,ValueError,TypeError):
                        verified = False
            location = dict(copy,verified=verified)
            if store == 'tianji' and sources == {row['path']}:
                location['previouslyVerified'] = True
            row.setdefault(store+'Copies',[]).append(location)
            if not row.get(store) or verified:
                row[store] = location
            row['updated'] = max(row['updated'],copy['updated'])
            if store=='grus' and group==task_keys.get(copy.get('taskKey')):
                row['grusTask'] = package.parent.name


def archived_checkpoint_metrics(group):
    parent=Path(group)
    if not parent.is_absolute() or parent.resolve()!=parent or not any(parent==r or r in parent.parents for r in ROOTS):
        raise PermissionError('超出个人目录范围')
    try:
        with os.scandir(parent) as entries:
            present=[e.name for e in entries if CK_NAME.fullmatch(e.name)]
    except FileNotFoundError:
        present=[]
    result=nas.remote('checkpoint-metrics',group=str(parent),exclude=present) if nas.enabled() else {}
    try:
        other=nas.remote('checkpoint-metrics',store='NAS-Orion',group=str(parent),exclude=present)
        for key,value in other.items():result.setdefault(key,value)
    except (OSError,ValueError,subprocess.SubprocessError):pass
    return result


def checkpoint_sources(tianji_inventory=None, remote_inventories=None, relay_available=False):
    rows={}
    scan=discovery.snapshot(H)
    discovered={r['path']:r for r in scan['items']}
    for parent,names in checkpoint_groups(H).items():
        for name,size in names.items():
            path=parent/name
            try:
                if path.exists():
                    record=discovered.get(str(path),{})
                    rows[str(path)]=dict(record,path=str(path),group=record.get('group',training_group(path)),name=name,present=True,bytes=size,
                                         localUpdated=int(path.stat().st_mtime),updated=int(path.stat().st_mtime),copies=[],
                                         transferable=path.is_dir() or path.is_file(),kind=record.get('kind','directory' if path.is_dir() else 'file'))
            except OSError:pass
    note=''
    try:
        copies=nas.copies(identities=True)
    except (OSError,ValueError,subprocess.SubprocessError):
        copies=[];note='NAS 暂时无法读取'
    nas_stores=nas.stores()
    for c in copies:
        path=Path(c['source'])
        if not any(r in path.parents or r.resolve() in path.parents for r in ROOTS) and str(path) not in discovered:continue
        row=rows.setdefault(str(path),dict(path=str(path),group=str(path.parent),name=path.name,present=False,bytes=c['bytes'],updated=c['updated'],copies=[]))
        row['copies'].append(c)
        row['updated']=max(row['updated'],c['updated'])
        # A verified receipt identifies a NAS replica already discovered through the mount.
        destination=str(Path(c['destination']).resolve()) if c.get('store','NAS')=='NAS' else c['destination']
        if c.get('verified') and destination!=str(path) and destination in rows:
            replica=rows.pop(destination)
            row.setdefault('otherLocal',[]).append(dict(path=destination,bytes=replica['bytes'],store='NAS',format=replica.get('format')))
    inventories = remote_inventories or {'Tianji': tianji_inventory or {'items': [], 'unavailable': True}}
    remote = inventories.get('Grus', {'items': [], 'unavailable': True})
    tianji_inventory = inventories.get('Tianji', {'items': [], 'unavailable': True})
    for target in grus.TARGETS:
        status=inventories.get(target, {'unavailable':True})
        if status.get('unavailable'):
            note=' · '.join(filter(None,(note,target+' 连接暂时不可用')))
    for row in rows.values():
        path=Path(row['path'])
        present=row.get('present',False)
        local=present and row.get('localStore','H800')!='NAS'
        root=Path(nas.NAS_ROOT)/('atlas-checkpoints-'+H.name)
        parent=root if root.exists() else Path(nas.NAS_ROOT)
        nas_ok=nas.enabled() and os.access(parent,os.W_OK|os.X_OK)
        capabilities={'NAS':dict(allowed=local and nas_ok, reason='' if local and nas_ok else
                      '此文件已位于 NAS' if present and not local else '本地副本已清理' if not present else 'NAS 未挂载或当前账号无写入权限')}
        orion=nas_stores['NAS-Orion']
        orion_ok=local and orion['available'] and orion.get('writable',False)
        capabilities['NAS-Orion']=dict(allowed=orion_ok,reason='' if orion_ok else orion.get('note') or '没有本地副本或目标目录不可写')
        for target in grus.TARGETS:
            status=inventories.get(target,{'unavailable':True})
            cap=grus.capability(path,target) if present else dict(allowed=False,reason='本地副本已清理')
            if cap['allowed'] and (not relay_available or status.get('unavailable') or status.get('writable') is False):
                cap=dict(allowed=False,reason='当前远端上传请使用 node11 登录' if not relay_available else target+' 连接不可用或目标目录无写入权限')
            capabilities[target]=cap
        row['uploadCapabilities']=capabilities
    # An ambiguous mounted NAS directory must not count as a second training run.
    local_names={Path(row['group']).name:row['group'] for row in rows.values()
                 if row.get('localStore','H800')!='NAS' and row.get('attribution')!='unconfirmed'}
    for row in rows.values():
        if row.get('localStore')=='NAS' and not row.get('originEvidence') and row.get('attribution')!='registered':
            match=local_names.get(Path(row['group']).name)
            if match and match!=row['group']:
                row['attribution']='unconfirmed'
    # A backup without source evidence is visible for review, not a second training run.
    pending=[row for row in rows.values() if row.get('attribution')=='unconfirmed']
    rows={key:row for key,row in rows.items() if row.get('attribution')!='unconfirmed'}
    merge_checkpoint_locations(rows,remote['items'],tianji_inventory['items'],nas.job_list(),inventories.get('AGX',{}).get('items',[]))
    pending.extend(row for row in rows.values() if row.get('attribution')=='unconfirmed')
    rows={key:row for key,row in rows.items() if row.get('attribution')!='unconfirmed'}
    groups={}
    for row in rows.values():groups.setdefault(row['group'],[]).append(row)
    identities={}
    dataset_roots=[*ROOTS,Path('/jfs/datasets/share/bodypipeline')/('runtime-'+H.name)]
    def dataset_safe(path):
        resolved=path.resolve(strict=True)
        if not any(resolved==r or r in resolved.parents for r in dataset_roots):
            raise PermissionError('超出数据集目录范围')
        return resolved
    for group,entries in groups.items():
        identity=task_metadata.describe(group,[Path(c['path']) for c in entries if c.get('present')],checkpoint_read_safe,dataset_safe)
        for copy in sorted((copy for c in entries for copy in c['copies'] if copy.get('verified') and copy.get('identity')),key=lambda c:-c['updated']):
            identity=task_metadata.merge(identity,copy['identity'])
        identities[group]=identity
    import nas_reconcile
    return dict(items=list(rows.values()),pending=pending,note=note,nasStores=nas_stores,nasRevision=nas_reconcile.revision(),identities=identities,discovery=scan['coverage'],discoveryStamp=scan['stamp'],discoveryRevision=scan.get('revision'))


def checkpoint_discovery_status():
    import nas_reconcile
    scan=discovery.snapshot(H)
    return dict(coverage=scan['coverage'],stamp=scan['stamp'],revision=scan.get('revision'),nasRevision=nas_reconcile.revision())

def cleanup_preview():
    copies={}
    for copy in nas.copies():
        if copy.get('verified'):copies.setdefault(copy['source'],[]).append(copy)
    active={j.get('meta',{}).get('resolved',j['source']) for j in nas.job_list() if j['state'] not in ('完成','失败')}
    items=[];skipped=[];seen=set()
    for parent,names in checkpoint_groups(H).items():
        for name in names:
            path=Path(parent)/name
            if str(path) not in copies or not path.exists():continue
            try:
                source=checkpoint_read_safe(path)
                if discovery.storage(source)=='NAS':continue
                if path.is_symlink() or source.is_mount() or not (source.is_file() or source.is_dir()):
                    raise ValueError('链接、挂载点或非普通文件，已保留')
                if source.stat().st_uid!=os.getuid():raise ValueError('不属于当前账号，已保留')
                if str(source) in active:raise ValueError('已有上传或清理任务，暂不清理')
                if str(source) in seen:continue
                seen.add(str(source))
                copy=max(copies[str(path)],key=lambda c:c['updated'])
                items.append(dict(path=str(path),resolved=str(source),identity=nas.cleanup_identity(source),
                                  bytes=copy.get('bytes'),destination=copy['destination'],store=copy.get('store','NAS')))
            except (OSError,ValueError) as exc:
                skipped.append(dict(path=str(path),reason=str(exc)))
    # Nested registered artifacts must never be deleted twice or implicitly by their parent.
    paths={Path(item['resolved']) for item in items}
    overlapping=set()
    for path in paths:
        for parent in path.parents:
            if parent in paths:overlapping.update((path,parent))
    safe_items=[]
    for item in items:
        if Path(item['resolved']) in overlapping:skipped.append(dict(path=item['path'],reason='与其他 checkpoint 目录重叠，请单独核对'))
        else:safe_items.append(item)
    return dict(items=safe_items,skipped=skipped,user=H.name,host=os.uname().nodename,
                note='' if copies else '当前 NAS 未发现带来源校验记录的完整备份；仅有同名目录不作为清理依据。',
                bytes=sum(c['bytes'] or 0 for c in safe_items),unknownBytes=sum(c['bytes'] is None for c in safe_items))


def cleanup_submit(body):
    requested=body.get('items')
    if not isinstance(requested,list) or not 1<=len(requested)<=1000:
        raise ValueError('请先预览并确认清理清单（每批最多 1000 项）')
    if any(not isinstance(c,dict) or not isinstance(c.get('path'),str) or not isinstance(c.get('identity'),str) or not re.fullmatch('[0-9a-f]{64}',c['identity']) for c in requested):
        raise ValueError('清理清单无效，请重新预览')
    current=cleanup_preview()
    candidates={c['path']:c for c in current['items']}
    reasons={c['path']:c['reason'] for c in current['skipped']}
    metas=[];skipped=[];seen=set()
    for selected in requested:
        path=selected['path']
        if path in seen:continue
        seen.add(path)
        candidate=candidates.get(path)
        if candidate is None:
            skipped.append(dict(path=path,reason=reasons.get(path,'本地副本或已校验 NAS 备份已不可用')));continue
        if candidate['identity']!=selected['identity']:
            skipped.append(dict(path=path,reason='预览后本地 checkpoint 已改变，请重新预览'));continue
        p=Path(path)
        metas.append(dict(path=path,resolved=candidate['resolved'],name=p.name,group=str(p.parent),kind='checkpoint',
                          cleanupIdentity=candidate['identity']))
    result=nas.enqueue_cleanup_batch(metas) if metas else dict(jobs=[],skipped=[])
    return dict(jobs=result['jobs'],skipped=skipped+result['skipped'])


def nas_batch_preview(mode='upload',store='NAS'):
    if mode not in ('upload','verify'):raise ValueError('无效 NAS 操作')
    stores=nas.stores()
    if store not in stores:raise ValueError('未知 NAS 目标')
    if not stores[store]['available']:raise ValueError(stores[store]['note'])
    import nas_reconcile
    copies=nas.remote('checkpoints',store=store)
    scan=discovery.snapshot(H)
    candidates={c['source']:c for c in nas_reconcile.candidates(H,scan['items'])} if mode=='verify' else {}
    if mode=='verify' and store=='NAS-Orion':
        candidates={c['source']:dict(c,evidence='Orion 来源归档记录') for c in copies}
    active={j.get('meta',{}).get('resolved',j['source']) for j in nas.job_list() if j['state'] not in ('完成','失败')}
    active.update(p for j in nas.job_list() if j['state'] not in ('完成','失败') for p in j.get('meta',{}).get('auditSources',[]))
    items=[];skipped=[];seen=set()
    for parent,names in checkpoint_groups(H).items():
        for name in names:
            path=Path(parent)/name
            if not path.exists() or (mode=='verify' and str(path) not in candidates):continue
            try:
                source=checkpoint_read_safe(path)
                if discovery.storage(source)=='NAS' or str(source) in seen:continue
                seen.add(str(source))
                if source.is_mount() or path.is_symlink() or source.stat().st_uid!=os.getuid():raise ValueError('不是当前账号可操作的 H800 实际副本')
                if str(source) in active:raise ValueError('已有上传、复核或清理任务')
                identity=nas.cleanup_identity(source)
                signature,size=nas.source_signature(source,cleanup=True)
                if any(c['source']==str(path) and c.get('verified') and (c.get('sourceIdentity')==identity or c.get('sourceSignature')==signature) for c in copies):
                    raise ValueError('已有与当前来源匹配的已校验 '+stores[store]['label']+' 备份')
                item=dict(path=str(path),resolved=str(source),identity=identity,bytes=size)
                if mode=='verify':item.update(destination=candidates[str(path)]['destination'],evidence=candidates[str(path)]['evidence'])
                items.append(item)
            except (OSError,ValueError) as exc:skipped.append(dict(path=str(path),reason=str(exc)))
    paths={Path(c['resolved']) for c in items}
    leaves=[]
    for item in items:
        if any(Path(item['resolved']) in p.parents for p in paths):
            skipped.append(dict(path=item['path'],reason='包含已单独登记的 checkpoint，避免重复备份整个训练目录'))
        else:leaves.append(item)
    return dict(items=leaves,skipped=skipped,user=H.name,mode=mode,destination=store,root=stores[store]['root'],
                bytes=sum(c['bytes'] for c in leaves),nasStores=stores)


def nas_batch_submit(body):
    mode=body.get('mode','upload');selected=body.get('items')
    store=body.get('destination','NAS')
    if store not in ('NAS','NAS-Orion'):raise ValueError('未知 NAS 目标')
    if not isinstance(selected,list) or not 1<=len(selected)<=1000:raise ValueError('请先预览备份清单（每批最多 1000 项）')
    if any(not isinstance(c,dict) or not isinstance(c.get('path'),str) or not isinstance(c.get('identity'),str) for c in selected):raise ValueError('清单无效')
    plan=nas_batch_preview(mode,store);current={c['path']:c for c in plan['items']}
    reasons={c['path']:c['reason'] for c in plan['skipped']}
    metas=[];skipped=[];seen=set()
    for item in selected:
        path=item['path']
        if path in seen:continue
        seen.add(path);candidate=current.get(path)
        if not candidate or candidate['identity']!=item['identity']:
            skipped.append(dict(path=path,reason=reasons.get(path,'来源或备份状态已变化，请重新预览')));continue
        p=Path(path)
        meta=dict(path=path,resolved=candidate['resolved'],group=str(p.parent),name=p.name,kind='checkpoint',uploadIdentity=candidate['identity'],nasStore=store)
        if mode=='verify':meta['destination']=candidate['destination']
        metas.append(meta)
    result=nas.enqueue_nas_batch(metas,'verify-nas' if mode=='verify' else 'upload') if metas else dict(jobs=[],skipped=[])
    return dict(jobs=result['jobs'],skipped=skipped+result['skipped'])


def route(method, target, body):
    if method == 'GET' and urlsplit(target).path == '/api/cpu-live':
        from cpu_usage import live_cpu_sample
        return 200, live_cpu_sample()
    if method == 'GET' and urlsplit(target).path == '/api/gpu-live':
        from gpu_usage import live_gpu_sample
        return 200, live_gpu_sample()
    u=urlsplit(target)
    q={k:v[-1] for k,v in parse_qs(u.query).items()}
    if method=='POST' and u.path=='/api/wandb-link':
        job=body.get('job')
        try:
            personal_job(job)
            folder=wandb_runs.validate_path(body.get('path'),job,safe)
            wandb_runs.save_binding(wandb_runs.binding_file(H,job),folder)
        except FileNotFoundError:return 404,dict(error='路径不存在，或目录中缺少对应的 .wandb 文件')
        except PermissionError:return 403,dict(error='当前账号无法读取该路径或保存关联')
        except (ValueError,RuntimeError) as exc:return 400,dict(error=str(exc))
        return 200,dict(path=str(folder))
    if method=='POST' and u.path=='/api/checkpoint-scan':
        try:result=scan_checkpoints(H,body.get('path'))
        except FileNotFoundError:return 404,dict(error='目录不存在，请检查 H800 路径')
        except PermissionError:return 403,dict(error='当前 H800 账号无权读取该目录')
        except ValueError as exc:return 400,dict(error=str(exc))
        return 200,dict(result,inventory=profile_inventory())
    if u.path=='/api/cleanup-preview' and method=='GET':return 200,cleanup_preview()
    if u.path=='/api/cleanup-submit' and method=='POST':return 202,cleanup_submit(body)
    if u.path=='/api/nas-batch-preview' and method=='GET':return 200,nas_batch_preview(q.get('mode','upload'),q.get('destination','NAS'))
    if u.path=='/api/nas-batch-submit' and method=='POST':return 202,nas_batch_submit(body)
    if method=='POST' and u.path in ('/api/upload','/api/remove-local'):
        destination=body.get('destination','NAS') if u.path=='/api/upload' else 'NAS'
        if destination not in ('NAS','NAS-Orion',*grus.TARGETS):return 400,{'error':'未知的上传目标'}
        if u.path=='/api/upload' and destination=='NAS' and not nas.enabled(): raise PermissionError(nas.unavailable_note())
        if destination=='NAS-Orion' and not nas.stores()['NAS-Orion']['available']:raise PermissionError(nas.stores()['NAS-Orion']['note'])
        path=Path(body.get('path',''))
        if path.name not in checkpoint_groups(H).get(path.parent,{}):
            return 400,{'error':'请选择已登记的 H800 checkpoint'}
        source=checkpoint_read_safe(path)
        record=next((r for r in discovery.snapshot(H)['items'] if r['path']==str(path)),{})
        if not (source.is_dir() or source.is_file()) or path.is_symlink():
            return 400,{'error':'本地 checkpoint 不可用'}
        if destination in ('NAS','NAS-Orion') and discovery.storage(source)=='NAS':
            return 409,{'error':'此 checkpoint 已位于 NAS，无需重复上传'}
        action='remove' if u.path=='/api/remove-local' else 'upload'
        if action=='remove' and discovery.storage(source)=='NAS':
            return 400,{'error':'本地清理仅支持 H800 checkpoint'}
        if destination in grus.TARGETS:
            capability=grus.capability(source,destination)
            if not capability['allowed']:return 400,{'error':capability['reason']}
            action='upload-'+destination.lower()
        if action=='remove' and not any(c['verified'] and c['source']==str(path) for c in nas.copies()):
            return 409,{'error':'未找到已校验的 NAS 副本'}
        grant=body.get('transferGrant',body.get('tianjiGrant')) if destination in grus.TARGETS else None
        if destination in grus.TARGETS and not re.fullmatch('[0-9a-f]{32}',grant or ''):
            return 403,dict(error='请通过 Atlas 登录后提交远端上传')
        meta = dict(name=path.name,group=str(path.parent),path=str(path),resolved=str(source),kind='checkpoint',artifactKind='file' if source.is_file() else 'directory')
        if destination in ('NAS','NAS-Orion'):meta['nasStore']=destination
        if action=='remove':meta['cleanupIdentity']=nas.cleanup_identity(source)
        if destination in grus.TARGETS:
            meta.update(payloadMode=capability['payload'],format=record.get('format'),gatewayRelay=bool(body.get('gatewayRelay')))
            if capability['payload']=='archive' and not meta['gatewayRelay']:
                return 409,dict(error='请通过当前 Atlas 网关提交原始格式上传')
        if action == 'upload-grus':
            task = body.get('grusTask') or grus.deployment_task(path)
            if not grus.valid_task(task):
                return 400, dict(error='请指定明确的训练任务目录名，不能使用路径、公共目录名或 checkpoint 编号')
            meta['grusTask'] = task
        return 202,nas.enqueue(meta,action,grant,body.get('failedRelayJobs',()) if meta.get('gatewayRelay') else ())
    routes={'/api/job-command':lambda:lookup_command(q.get('id','')),'/api/nas':nas.catalog,'/api/uploads':nas.job_list,'/api/cluster':cluster,'/api/checkpoint-groups':lambda:checkpoint_index(H),'/api/checkpoints':lambda:checkpoint_detail(H,q.get('group',''),checkpoint_read_safe),'/api/size':lambda:measure(q),'/api/overview':overview,'/api/jobs':jobs,'/api/files':lambda:files(q),'/api/detail':lambda:detail(q.get('id',''),(q.get('metric'),q.get('axis')))}
    routes['/api/checkpoint-sources']=lambda:checkpoint_sources(body.get('tianjiInventory'),body.get('remoteInventories'),body.get('relayAvailable',False))
    routes['/api/checkpoint-discovery']=checkpoint_discovery_status
    routes['/api/checkpoint-archive-metrics']=lambda:archived_checkpoint_metrics(q.get('group',''))
    routes['/api/training-summary']=lambda:charts.training_summary(H,safe)
    routes['/api/profile-inventory']=profile_inventory
    if method=='GET' and u.path in ('/api/training-usage','/api/gpu-usage'):
        days=int(q.get('days','7'))
        gpu_only=u.path=='/api/gpu-usage'
        outcomes={}
        if not gpu_only:
            outcomes=body.get('outcomes',{})
            outcomes.setdefault(H.name,{}).update(training_results())
        rows=charts.usage_rows(charts.usage_lines(days,int(time.monotonic()//300)),outcomes,gpu_only=gpu_only)
        return 200,dict(users=rows,stamp=int(time.time()),days=days)
    routes['/api/training-charts']=lambda:charts.training_charts(H,safe)
    from gpu_efficiency import snapshot as gpu_efficiency
    routes['/api/gpu-efficiency']=gpu_efficiency
    routes['/api/node-history']=charts.read_history
    from reservations import snapshot as reservation_snapshot
    routes['/api/reservations']=reservation_snapshot
    routes['/api/assets']=assets
    if method!='GET' or u.path not in routes:return 404,{'error':'接口不存在'}
    return 200,routes[u.path]()

def serve_worker():
    # This process runs inside the authenticated user's sshd session.
    import sys
    print(json.dumps({'ready':True,'user':H.name,'uid':os.getuid()}),flush=True)
    for line in sys.stdin:
        try:
            req=json.loads(line)
            status,value=route(req['method'],req['target'],req['body'])
            reply=json.dumps([status,value],allow_nan=False)
        except PermissionError:reply=json.dumps([403,{'error':'无权访问该目录或资源'}])
        except (FileNotFoundError,OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):
            reply=json.dumps([400,{'error':'资源不可用或请求无效'}])
        print(reply,flush=True)


if __name__=='__main__':
    os.umask(0o077)
    serve_worker()
