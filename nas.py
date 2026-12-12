"""NAS dataset catalog and checksum-verified checkpoint uploads."""
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
import grus
import tianji
from pathlib import Path

HOME = Path.home()
SCRATCH = Path('/scratch') / HOME.name
LEGACY_JOBS = SCRATCH / 'h800-atlas-uploads'
JOBS = HOME / '.local/share/h800-atlas/uploads'
# Shared mount; all operations retain the authenticated H800 user's filesystem identity.
NAS_ROOT = '/nfs/datasets'

def enabled():
    return Path(NAS_ROOT).is_mount() and os.access(NAS_ROOT, os.R_OK | os.X_OK)

def unavailable_note():
    return 'NAS /nfs/datasets 未挂载或当前账号无读取权限'

def destination_path(value):
    path = Path(value)
    root = Path(NAS_ROOT)
    if not enabled() or not path.is_absolute() or root not in path.parents or path.resolve() != path:
        raise ValueError('NAS 目标路径不可用或已改变')
    return str(path)

def catalog():
    if not enabled():return dict(datasets=[],enabled=False,root=NAS_ROOT,note=unavailable_note())
    return dict(remote('list'),enabled=True)


def legacy_copies():
    """Historical Orion jobs are evidence of an old upload, never current integrity proof."""
    rows={}
    for job in job_list():
        dest=job.get('destination','')
        if job.get('action','upload')!='upload' or job.get('state')!='完成' or not dest.startswith('/mnt/orion/data/public/'):continue
        rows[(job['source'],dest)]=dict(source=job['source'],destination=dest,bytes=job.get('bytes'),
            updated=job.get('updated',job['started']),store='NAS-Orion',verified=False,previouslyVerified=True)
    return list(rows.values())


def stores():
    import nas_orion
    roots=sorted({r['destination'].split('/checkpoints/')[0] for r in legacy_copies() if '/checkpoints/' in r['destination']})
    return {'NAS':dict(label='NAS · datasets',root=NAS_ROOT,available=enabled(),note='' if enabled() else unavailable_note()),
            'NAS-Orion':dict(label='NAS · Orion',host='172.30.80.1',root=nas_orion.ROOT,legacyRoots=roots,
                             archiveRoot=nas_orion.ROOT+'/atlas-checkpoints-'+HOME.name,
                             **nas_orion.status())}


def copies(**params):
    rows=remote('checkpoints',**params) if enabled() else []
    import nas_orion
    try:old=nas_orion.remote('checkpoints',**params)
    except (OSError,ValueError,subprocess.SubprocessError):old=legacy_copies()
    return rows+old

REMOTE = """
import json, os, re, shutil, sys, time
from pathlib import Path
q=json.load(sys.stdin)
root=Path(q['root'])
if root.resolve()!=root:raise ValueError('Invalid NAS root')
if q['action'] in ('checkpoints','checkpoint-metrics'):
    metrics=q['action']=='checkpoint-metrics'
    group=Path(q['group']) if metrics else None
    exclude=set(q.get('exclude',()))
    rows=[]
    def receipt(path):
        try:
            if path.resolve()!=path or path.stat().st_size>2000000:return {}
            return json.loads(path.read_text())
        except (OSError,ValueError):return {}
    def add(src,p,size,verified,source_signature=None):
        if metrics and (not verified or src.parent!=group or src.name in exclude):return
        if p.name!=src.name or p.name.startswith('.'):return
        if not src.is_absolute() or '..' in src.parts or not (p.is_dir() or p.is_file()) or p.resolve()!=p:return
        # An in-progress archive can create the full directory tree before copying files.
        if not metrics and p.is_dir() and not any(files for _,_,files in os.walk(p,followlinks=False)):return
        if q.get('requireProof'):verified=verified and (str(src),str(p)) in {(c['source'],c['destination']) for c in q.get('registeredCopies',[])}
        if metrics and not verified:return
        rows.append(dict(source=str(src),destination=str(p),bytes=size,verified=bool(verified),store='NAS',sourceSignature=source_signature,updated=int(p.stat().st_mtime)))
    # Per-user archive directories prevent collisions without binding the shared root to one user.
    archives=[root/'checkpoints', *root.glob('atlas-checkpoints-*')]
    archives.extend(Path(p)/'checkpoints' for p in q.get('legacyRoots',[]) if root in Path(p).parents and Path(p).resolve()==Path(p))
    for manifest in (m for archive in archives for m in archive.glob('*/*/*/.atlas-checkpoint.json')):
        if manifest.parent.name.startswith('.') or not re.fullmatch('[a-f0-9]{24}',manifest.parent.name):continue
        data=receipt(manifest)
        if data.get('kind')=='checkpoint':
            src=Path(data['path'])
            if metrics and data.get('source',str(src))!=str(src):continue
            if src.name==manifest.parents[1].name:add(src,manifest.parent/src.name,data.get('bytes'),True,manifest.parent.name)
    for archive in root.glob('h800-*'):
        if not archive.is_dir() or archive.resolve()!=archive:continue
        inv=receipt(archive/'inventory.json').get('checkpoint_dirs',{})
        for original,entry in inv.items():
            src=Path(original)
            if metrics and (src.parent!=group or src.name in exclude):continue
            if not src.is_absolute() or '..' in src.parts:continue
            dest=archive/src.relative_to('/')
            if not dest.is_dir() or not re.fullmatch(r'(?:checkpoint-|global_step_)?[0-9]+',src.name):continue
            verified=False
            for parent in [dest,*dest.parents]:
                if parent==archive:break
                proof=receipt(parent/'NAS_ARCHIVE_RECEIPT.json')
                if proof.get('source')==str(Path('/')/parent.relative_to(archive)) and proof.get('verified_utc') and 'checksum' in str(proof.get('verification','')):
                    verified=True
                    break
            add(src,dest,entry[1],verified)
    for copy in q.get('registeredCopies',[]):
        src=Path(copy['source']);p=Path(copy['destination'])
        if root not in p.parents:continue
        previous=len(rows)
        add(src,p,copy['bytes'],True)
        if len(rows)>previous:rows[-1]['sourceIdentity']=copy.get('sourceIdentity')
    if metrics:
        result={}
        def archive_file(path):
            if root not in path.parents or path.resolve()!=path:raise ValueError('Invalid archive path')
            return path
        for row in sorted(rows,key=lambda r:(-r['updated'],r['destination'])):
            source=row['source']
            if source in result:continue
            dest=Path(row['destination'])
            match=re.search(r'[0-9]+$',dest.name)
            if not dest.is_dir() or not match:continue
            step=int(match[0])
            state=read_state(dest/'trainer_state.json',archive_file)
            if state.get('global_step') not in (None,step):continue
            values=checkpoint_metrics(state,step,True)
            if any(values[key] is not None for key in ('epoch','epochs','loss','lr')):
                result[source]=dict(path=source,**values)
        rows=list(result.values())
    if not metrics and q.get('identities'):
        identities={}
        def identity_file(path):
            if root not in path.parents or path.resolve()!=path:raise ValueError('Invalid archive path')
            return path
        for row in sorted(rows,key=lambda r:-r['updated']):
            if not row['verified']:continue
            group=str(Path(row['source']).parent)
            if group not in identities:
                dest=Path(row['destination'])
                identities[group]=describe(dest.parent,[dest],identity_file,source_group=group)
            row['identity']=identities[group]
    print(json.dumps(rows))
elif q['action']=='list':
    rows=[]
    def add(p,**v):
        rows.append(dict(v,path=str(p),location='NAS',updated=int(p.stat().st_mtime)))
    errors=[]
    def error(e):errors.append(e.filename)
    deadline=time.monotonic()+12
    visited=0
    for directory,dirs,files in os.walk(root,followlinks=False,onerror=error):
        visited+=1
        if time.monotonic()>deadline or visited>6000:
            errors.append('discovery limit');break
        p=Path(directory)
        if p==root:dirs[:]=[n for n in dirs if n!='checkpoints' and not n.startswith('atlas-checkpoints-')]
        if '.atlas-dataset.json' in files and (p/'data').is_dir():
            v=json.loads((p/'.atlas-dataset.json').read_text())
            add(p/'data',**{k:v.get(k) for k in ('name','robot','kind','episodes','frames','jobId','bytes','source')})
            dirs.clear()
        elif 'meta' in dirs and (p/'meta/info.json').is_file():
            v=json.loads((p/'meta/info.json').read_text())
            add(p,name=v.get('dataset_name') or p.name,robot=v.get('robot_type') or 'NAS',kind='LeRobot',
                episodes=v.get('total_episodes'),frames=v.get('total_frames'))
            dirs.clear()
        else:
            dirs[:]=[n for n in dirs if not n.startswith(('.','checkpoint-','global_step')) and n not in ('videos','images','optimizer_0')]
    usage=shutil.disk_usage(root)
    note='NAS 目录较多，当前展示已发现的数据集，部分目录尚未扫描' if 'discovery limit' in errors else '部分 NAS 目录不可读' if errors else ''
    print(json.dumps(dict(datasets=sorted(rows,key=lambda x:-x['updated']),root=str(root),
          total=usage.total,free=usage.free,partial=bool(errors),note=note,stamp=int(time.time()))))
else:
    key=q['key']; version=q['version']
    assert re.fullmatch(r'[A-Za-z0-9_.-]+-[a-f0-9]{12}',key) and re.fullmatch(r'[a-f0-9]{24}',version)
    checkpoint=q['checkpoint']
    if not checkpoint or checkpoint.startswith('.') or '/' in checkpoint or chr(92) in checkpoint or not checkpoint.isprintable():raise ValueError('Invalid checkpoint')
    owner=q['user']
    assert re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,63}',owner)
    parent=root/('atlas-checkpoints-'+owner)/key/checkpoint
    final=parent/version
    stage=parent/('.partial-'+version)
    assert root.resolve()==root and parent.resolve()==parent and stage.resolve()==stage and final.resolve()==final
    parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    if q['action']=='prepare':
        if not final.exists():
            stage.mkdir(mode=0o700,parents=True,exist_ok=True)
            if q.get('artifactKind','directory')!='file':(stage/checkpoint).mkdir(mode=0o700,exist_ok=True)
    elif q['action']=='publish':
        if not final.exists():
            (stage/'.atlas-checkpoint.json').write_text(json.dumps(q['meta'],ensure_ascii=False))
            stage.rename(final)
    print(json.dumps(dict(done=(final/'.atlas-checkpoint.json').is_file(),stage=str(stage/checkpoint),final=str(final/checkpoint))))
"""

def remote(action, store='NAS', **params):
    if store=='NAS-Orion':
        import nas_orion
        return nas_orion.remote(action,**params)
    if store!='NAS':raise ValueError('未知 NAS 目标')
    if not enabled():raise OSError(unavailable_note())
    if action in ('checkpoints','checkpoint-metrics'):
        import nas_reconcile
        params['registeredCopies']=nas_reconcile.verified_receipts()
    script=REMOTE
    if action=='checkpoints' and params.get('identities'):
        script=Path(__file__).with_name('task_metadata.py').read_text()+'\n'+script
    if action=='checkpoint-metrics':
        script=Path(__file__).with_name('checkpoint_state.py').read_text()+'\n'+script
    r=subprocess.run([sys.executable,'-E','-s','-B','-c',script],input=json.dumps(dict(action=action,root=NAS_ROOT,user=HOME.name,**params)),
                     capture_output=True,text=True,timeout=45,check=True)
    return json.loads(r.stdout)

def write_job(job):
    path=JOBS/(job['id']+'.json')
    job['updated']=int(time.time())
    with tempfile.NamedTemporaryFile(dir=JOBS,mode='w',delete=False) as temp:
        try:
            json.dump(job,temp,ensure_ascii=False)
            temp.flush()
            os.replace(temp.name,path)
        finally:Path(temp.name).unlink(missing_ok=True)

def job_list():
    rows={}
    for folder in (LEGACY_JOBS,JOBS):
        for p in folder.glob('*.json'):
            try:
                row=json.loads(p.read_text())
                row.setdefault('updated',int(p.stat().st_mtime))
                rows[row['id']]=row
            except (OSError,KeyError,ValueError):
                continue
    for job in rows.values():
        if job['state'] in ('完成','失败') or not job.get('pid'):continue
        if job.get('host','h800-node11')==os.uname().nodename.lower() and not Path('/proc',str(job['pid'])).exists():
            job.update(state='失败',error='操作进程已退出，请重试以复核目标文件。')
    return sorted(rows.values(),key=lambda j:-j['started'])

def enqueue(checkpoint, action='upload', job_id=None, failed_relays=()):
    JOBS.mkdir(mode=0o700,parents=True,exist_ok=True)
    with (JOBS/'submit.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        for j in job_list():
            if j['id'] in failed_relays and j.get('meta',{}).get('gatewayRelay') and j.get('state')!='完成':
                j.update(state='失败',error='传输连接中断，可重新提交');write_job(j)
            same_source=j.get('meta',{}).get('resolved',j['source'])==checkpoint.get('resolved',checkpoint['path'])
            if Path(checkpoint['path']).parts[1:2]==('scratch',) and j.get('host')!=os.uname().nodename.lower():same_source=False
            if not same_source or j['state'] in ('完成','失败'):continue
            if not j.get('meta',{}).get('gatewayRelay') and j.get('host','h800-node11')==os.uname().nodename.lower():
                try:os.kill(j.get('pid',0) or -99999999,0)
                except ProcessLookupError:
                    j.update(state='失败',error='上传进程已退出，可重新上传');write_job(j)
                    continue
            previous=j.get('action','upload')
            if action==previous and checkpoint.get('nasStore','NAS')==j.get('meta',{}).get('nasStore','NAS'):
                if action=='upload-grus' and checkpoint.get('grusTask')!=j['meta'].get('grusTask'):
                    raise ValueError('该 checkpoint 正在上传到另一个 Grus 任务目录')
                return j
            if 'remove' in (action,previous):
                raise ValueError('该 checkpoint 已有上传或清理任务，请完成后再清理或上传')
        job=dict(id=job_id or uuid.uuid4().hex,host=os.uname().nodename.lower(),source=checkpoint['path'],meta=checkpoint,action=action,started=int(time.time()),state='等待复核' if action=='remove' else '待传输',percent=0)
        if checkpoint.get('gatewayRelay'):
            write_job(job)
            return job
        # Worker takes this same lock before reading the submitted record.
        child=subprocess.Popen([sys.executable,__file__,job['id']],start_new_session=True,
                               stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        job['pid']=child.pid
        write_job(job)
        return job

def enqueue_nas_batch(checkpoints,action='upload'):
    """One worker drains a batch, avoiding hundreds of processes waiting on NAS."""
    if action not in ('upload','remove','verify-nas'):raise ValueError('无效 NAS 批量操作')
    JOBS.mkdir(mode=0o700,parents=True,exist_ok=True)
    jobs=[];skipped=[];created=[]
    with (JOBS/'submit.lock').open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        active={j.get('meta',{}).get('resolved',j['source']):j for j in job_list() if j['state'] not in ('完成','失败')}
        for meta in checkpoints:
            existing=active.get(meta['resolved'])
            if existing:
                if existing.get('action')==action and existing.get('meta',{}).get('nasStore','NAS')==meta.get('nasStore','NAS'):jobs.append(existing)
                else:skipped.append(dict(path=meta['path'],reason='已有上传、核验或清理任务'))
                continue
            job=dict(id=uuid.uuid4().hex,host=os.uname().nodename.lower(),source=meta['path'],meta=meta,
                     action=action,started=int(time.time()),state='待传输' if action=='upload' else '等待复核',percent=0)
            active[meta['resolved']]=job;created.append(job);jobs.append(job)
        if created:
            child=None
            try:
                child=subprocess.Popen([sys.executable,__file__,'--remove-batch' if action=='remove' else '--nas-batch',*[j['id'] for j in created]],
                                       start_new_session=True,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                for job in created:
                    job['pid']=child.pid;write_job(job)
            except Exception:
                if child is not None:child.terminate();child.wait()
                for job in created:
                    job.update(state='失败',error='批量操作进程未能启动，请重新预览')
                    try:write_job(job)
                    except OSError:pass
                raise
    return dict(jobs=jobs,skipped=skipped)


def enqueue_cleanup_batch(checkpoints):
    return enqueue_nas_batch(checkpoints,'remove')


def source_signature(root,cleanup=False):
    digest=hashlib.sha256()
    size=0
    if root.is_symlink():raise ValueError('不能备份链接本身，请选择实际 checkpoint')
    if root.is_file():
        st=root.stat()
        return hashlib.sha256(str((st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)).encode()).hexdigest()[:24],st.st_size
    if not root.is_dir():raise ValueError('Checkpoint 不是普通文件或目录')
    def fail(e):raise e
    for directory,dirs,files in os.walk(root,followlinks=False,onerror=fail):
        dirs.sort();files.sort()
        for name in dirs+files:
            p=Path(directory)/name
            st=p.lstat()
            if cleanup and (st.st_uid!=os.getuid() or p.is_mount()):
                raise ValueError('checkpoint 含其他用户的文件或挂载点，已保留本地目录')
            rel=str(p.relative_to(root))
            if p.is_symlink():
                target=os.readlink(p)
                if os.path.isabs(target) or not p.resolve().is_relative_to(root):
                    raise ValueError('Checkpoint 含指向目录外或绝对路径的链接：'+rel)
            elif p.is_file():size+=st.st_size
            elif not p.is_dir():raise ValueError('不支持特殊文件：'+rel)
            digest.update(os.fsencode(rel)+b'\0'+str((st.st_mode,st.st_mtime_ns,st.st_size,st.st_ctime_ns,st.st_ino,st.st_dev)).encode()+b'\0')
    return digest.hexdigest()[:24],size

def compare_cleanup_copy(cmd, size, update):
    """Count regular-file bytes only after rsync reports an unchanged entry."""
    checked = 0
    matched = True
    last_report = 0
    update('重新校验', bytes=size, checkedBytes=0)
    with tempfile.TemporaryFile() as errors, subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=errors, text=True) as proc:
        for line in proc.stdout:
            # With -ii even unchanged files are itemized. Reject every other record,
            # including extra destination files, changed links and unknown output.
            entry = re.fullmatch(r'\.([fdL]) {9}\|([0-9]+)\n', line)
            if not entry:
                matched = False
                continue
            if entry[1] != 'f':
                continue
            checked += int(entry[2])
            now = time.monotonic()
            if now - last_report >= 1:
                update('重新校验', bytes=size, checkedBytes=checked)
                last_report = now
        if proc.wait():
            errors.seek(0)
            raise RuntimeError('NAS 复核失败：'+errors.read(250).decode(errors='replace'))
    if matched and checked == size:
        update('重新校验', bytes=size, checkedBytes=checked)
        return True
    return False


def cleanup_identity(path):
    st=path.lstat()
    # Include the tree, not only directory timestamps (several writes can share a clock tick).
    # Hash to text so nanosecond timestamps survive a JavaScript JSON round trip exactly.
    values=[st.st_dev,st.st_ino,st.st_mode,st.st_size,st.st_mtime_ns,st.st_ctime_ns,source_signature(path,cleanup=True)[0]]
    return hashlib.sha256(json.dumps(values).encode()).hexdigest()


def remove_verified_copy(path, job, update):
    candidates=[c for c in copies() if c['source']==job['source'] and c['verified']]
    if not candidates:raise ValueError('未找到该 checkpoint 的已校验 NAS 副本')
    if path.is_symlink() or path.is_mount() or path!=Path(job['meta']['resolved']) or path.stat().st_uid!=os.getuid():
        raise ValueError('本地目录归属或路径已改变')
    if job['meta'].get('cleanupIdentity') and cleanup_identity(path)!=job['meta']['cleanupIdentity']:
        raise ValueError('本地 checkpoint 在确认后发生变化，请重新预览')
    before=path.stat()
    is_file=path.is_file()
    signature,size=source_signature(path,cleanup=True)
    if not size:raise ValueError('本地 checkpoint 为空，请检查目录')
    for copy in sorted(candidates,key=lambda c:-c['updated']):
        destination=copy['destination']
        if copy.get('store')=='NAS-Orion':
            import nas_orion
            nas_orion.verify(path,destination,update)
            break
        dest=Path(destination_path(destination))
        if dest.is_file()!=is_file or (not is_file and not dest.is_dir()):continue
        suffix='' if is_file else '/'
        cmd=['rsync','-rl','--protect-args','--checksum','--dry-run','--delete',
             '-ii','--outbuf=L','--out-format=%i|%l',str(path)+suffix,str(dest)+suffix]
        if compare_cleanup_copy(cmd,size,update):break
    else:raise ValueError('NAS 与本地内容不同，已保留本地副本')
    if source_signature(path,cleanup=True)[0]!=signature or not os.path.samestat(before,path.stat()):
        raise ValueError('校验期间本地目录发生变化，已取消删除')
    # Detach the verified directory so a recreated checkpoint at the old name is never removed.
    staged=path.with_name('.atlas-cleanup-'+job['id'])
    if staged.exists():raise ValueError('清理暂存目录已存在')
    update('清理中',destination=destination,staging=str(staged))
    path.rename(staged)
    try:
        after=staged.lstat()
        # Renaming a single file changes its ctime; its inode, size and mtime must stay fixed.
        stable=(after.st_size,after.st_mtime_ns,after.st_mode)==(before.st_size,before.st_mtime_ns,before.st_mode) if is_file else source_signature(staged,cleanup=True)[0]==signature
        if not os.path.samestat(before,after) or not stable:
            raise ValueError('本地目录在清理前已改变')
    except Exception:
        if not os.path.lexists(path):staged.rename(path)
        raise
    if is_file:staged.unlink()
    else:shutil.rmtree(staged)
    update('完成',percent=100,bytes=size,staging=None)


def transfer_files(cmd, update, *, pass_fds=()):
    with subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,errors='replace',pass_fds=pass_fds) as proc:
        last=0;tail=''
        for line in proc.stdout:
            tail=line.strip() or tail
            m=re.match(r'\s*([\d,]+)\s+(\d+)%',line)
            if m and time.monotonic()-last>=1:
                # A transient status-store failure must not close rsync's output pipe.
                try:update('传输中',percent=min(99,int(m[2])),processedBytes=int(m[1].replace(',','')))
                except OSError:pass
                last=time.monotonic()
        if proc.wait():raise RuntimeError('rsync 失败：'+tail[:240])


def worker(jid):
    # Home is NFS: a shared lock requires a readable file descriptor.
    with (JOBS/'submit.lock').open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_SH)
        job=json.loads((JOBS/(jid+'.json')).read_text())
    def update(state,**extra):
        job.update(state=state,**extra);write_job(job)
    try:
        # Keep the NAS lock name compatible with already running workers.
        target={'upload-grus':'grus','upload-tianji':'tianji','upload-agx':'agx'}.get(job.get('action'),'nas')
        store=job.get('meta',{}).get('nasStore','NAS')
        if target=='nas' and store=='NAS-Orion':target='orion'
        lock_name='transfer.lock' if target=='nas' else 'transfer-'+target+'.lock'
        source_key=hashlib.sha256(os.fsencode(job['meta']['resolved'])).hexdigest()
        with (JOBS/lock_name).open('a+') as lock, (JOBS/('source-'+source_key+'.lock')).open('a+') as source_lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            fcntl.flock(source_lock,fcntl.LOCK_EX if job.get('action')=='remove' else fcntl.LOCK_SH)
            update('清点文件')
            original=Path(job['source'])
            if original.is_symlink():raise ValueError('不能操作链接目录')
            path=original.resolve(strict=True)
            if str(path)!=job['meta']['resolved'] or not (path.is_dir() or path.is_file()):raise ValueError('Checkpoint 源路径已更改')
            if job['action'] in ('upload-tianji','upload-grus','upload-agx'):
                tianji.upload(path,job,update)
                return
            if job.get('action')=='remove':
                update('重新校验')
                remove_verified_copy(path,job,update)
                return
            if job.get('action')=='verify-nas':
                import nas_reconcile
                import nas_orion
                verify=nas_orion.verify if store=='NAS-Orion' else nas_reconcile.verify
                proof=verify(path,job['meta']['destination'],update)
                update('完成',percent=100,bytes=proof['bytes'],destination=proof['destination'],verified=True)
                return
            if job['meta'].get('uploadIdentity') and cleanup_identity(path)!=job['meta']['uploadIdentity']:
                raise ValueError('来源在确认后发生变化，请重新预览备份清单')
            version,size=source_signature(path)
            group=Path(job['meta']['group'])
            title=re.sub(r'[^A-Za-z0-9_.-]+','-',group.name).strip('-.')[:72] or 'training'
            key=title+'-'+hashlib.sha256(os.fsencode(group)).hexdigest()[:12]
            args=dict(key=key,version=version,checkpoint=job['meta']['name'],artifactKind='file' if path.is_file() else 'directory')
            target=remote('prepare',store=store,**args)
            job['destination']=target['final']
            base=['rsync','-rlt','--links','--protect-args']
            def endpoints(where):
                if store=='NAS-Orion':
                    import nas_orion
                    return nas_orion.endpoints(path,where)
                suffix='/' if path.is_dir() else ''
                return [str(path)+suffix,destination_path(where)+suffix]
            if not target['done']:
                update('传输中',bytes=size)
                cmd=base+['--partial','--info=progress2','--outbuf=L']+endpoints(target['stage'])
                transfer_files(cmd,update)
            update('校验中')
            check=subprocess.run(base+['--checksum','--dry-run','--itemize-changes','--delete']+
                 endpoints(target['final'] if target['done'] else target['stage']),capture_output=True,text=True,check=True)
            if check.stdout.strip() or source_signature(path)[0]!=version:raise RuntimeError('源与 NAS 校验不一致，请在源目录稳定后重试')
            if not target['done']:
                remote('publish',store=store,meta=dict(job['meta'],bytes=size,source=str(path)),**args)
            if store=='NAS-Orion':
                import nas_orion
                nas_orion.verify(path,target['final'],update)
            update('完成',percent=100,bytes=size)
    except Exception as e:
        msg=(e.stderr or '').strip()[:250] if isinstance(e,subprocess.CalledProcessError) else str(e)[:250]
        update('失败',error=msg or '传输命令失败，请检查 NAS 连接及权限')

if __name__=='__main__':
    os.umask(0o077)
    if sys.argv[1] in ('--remove-batch','--nas-batch'):
        for jid in sys.argv[2:]:worker(jid)
    else:worker(sys.argv[1])
