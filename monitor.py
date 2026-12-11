"""Slurm accounting and saved training metadata for the H800 workbench."""
import json
import hashlib
import os
import tempfile
import training_eta
import checkpoint_discovery as discovery
from scheduler import scheduling, command_details
from cpu_usage import add_cpu_usage
from gpu_usage import add_gpu_usage
from insights import gpu_counts, queue_forecasts, saved_time
from checkpoint_state import checkpoint_metrics, number, read_state
import re
import subprocess
import threading
import time
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

CK_NAME = re.compile(r'(?:checkpoint-|global_step_)?(\d+)$')
_cluster_lock = threading.Lock()
_cluster_sample = {}


def slurm(*args):
    result = subprocess.run(args, capture_output=True, text=True, timeout=9, check=True)
    return result.stdout.splitlines()


@lru_cache(maxsize=256)
def expand_nodes(expr):
    if '[' not in expr:
        return expr.split(',')
    return slurm('scontrol', 'show', 'hostnames', expr)


def cluster():
    global _cluster_sample
    with _cluster_lock:
        if time.time() - _cluster_sample.get('stamp', 0) < 10:
            return _cluster_sample
        nodes = {}
        for line in slurm('sinfo', '-a', '-N', '-h', '-o', '%N|%T|%G|%E'):
            name, state, hardware, reason = line.split('|', 3)
            nodes[name] = dict(name=name, state=state, hardware=hardware, reason=reason, jobs=[])
        try:
            for line in slurm('scontrol','-d','-o','show','node'):
                fields=dict(re.findall(r'(\w+)=([^\s]*)',line))
                if fields.get('NodeName') in nodes:
                    node=nodes[fields['NodeName']]
                    node['gpu']=gpu_counts(fields)
                    node['cpu']={key:float(fields[field]) if re.fullmatch(r'\d+(?:\.\d+)?',fields.get(field,'')) else None
                                 for key,field in [('allocated','CPUAlloc'),('effective','CPUEfctv'),('total','CPUTot'),('load','CPULoad')]}
        except (OSError,subprocess.SubprocessError):
            pass
        fields = ['id','user','state','elapsed','limit','nodes','reason','partition',
                  'gres','expected','submitted','name','priority','qos','workdir','command']
        rows = []
        sep='\x1f'
        fmt=sep.join(['%i','%u','%T','%M','%l','%N','%R','%P','%b','%S','%V','%j','%Q','%q','%Z','%o'])
        owner=Path.home().name
        queue_stamp = time.time()
        for line in slurm('squeue','-a','-r','-h','-o',fmt):
            job=dict(zip(fields,line.split(sep,len(fields)-1)))
            if job.get('command') in ('N/A','(null)','None','Unknown'):
                job['command']=''
            if job['user']!=owner and job['state']=='PENDING':job.pop('expected',None)
            rows.append(job)
            if job['state'] != 'PENDING' and job['nodes'] not in ('', '(null)', 'N/A'):
                for host in expand_nodes(job['nodes']):
                    if host in nodes:
                        nodes[host]['jobs'].append(job)
        training_eta.attach(rows)
        for job in rows:
            for hosts, ids in job.pop('cpuLayout', {}).items():
                for host in expand_nodes(hosts):
                    if host in nodes:
                        nodes[host].setdefault('jobCpuIds', {})[job['id']] = ids
            for hosts, cards in job.pop('gpuLayout', {}).items():
                for host in expand_nodes(hosts):
                    if host in nodes:
                        nodes[host].setdefault('jobCards', {})[job['id']] = cards
        add_cpu_usage(nodes)
        add_gpu_usage(nodes)
        _cluster_sample = dict(owner=owner,scheduling=scheduling(),forecasts=queue_forecasts(rows,owner),nodes=sorted(nodes.values(),key=lambda n:n['name']), jobs=rows,
                               stamp=int(time.time()), queueStamp=queue_stamp, zone=time.strftime('%Z'))
        return _cluster_sample


def inventory(home):
    src=home/'nas-archive-20261112/inventory.json'
    if not src.is_file():
        return {}
    with src.open() as stream:
        return json.load(stream)['checkpoint_dirs']


def checkpoint_groups(home):
    groups=defaultdict(dict)
    # Historical archive receipts remain visible after local cleanup.
    for value, entry in inventory(home).items():
        path=Path(value)
        if CK_NAME.fullmatch(path.name):
            if path.exists():path=path.resolve()
            groups[path.parent][path.name]=entry[1]
    for row in discovery.snapshot(home)['items']:
        path=Path(row['path'])
        groups[path.parent].setdefault(path.name,row['bytes'])
    return groups


def scan_checkpoints(home, value):
    if not isinstance(value,str) or not value.strip():raise ValueError('请输入训练输出目录的绝对路径')
    root=Path(value.strip()).expanduser()
    if not root.is_absolute():raise ValueError('请输入绝对路径或以 ~/ 开头的路径')
    root=root.resolve(strict=True)
    if not root.is_dir() or len(root.parts)<4 or discovery.excluded(root):
        raise ValueError('请选择正式训练的输出目录')
    next(root.iterdir(),None)
    index=home/'.local/share/h800-atlas/checkpoint-scans'
    discovery.atomic(index/(hashlib.sha256(os.fsencode(root)).hexdigest()+'.json'),[str(root)])
    result=discovery.snapshot(home,True)
    found=[r for r in result['items'] if Path(r['path'])==root or root in Path(r['path']).parents]
    return dict(path=str(root),count=len(found),skipped=result['coverage']['unreadable'],coverage=result['coverage'])


def checkpoint_index(home):
    records={r['path']:r for r in discovery.snapshot(home)['items']}
    groups={}
    representatives={}
    for parent,names in checkpoint_groups(home).items():
        for name,size in names.items():
            path=parent/name
            row=records.get(str(path),{})
            if row.get('attribution')=='unconfirmed':continue
            group=row.get('group',str(discovery.training_root(path)))
            run=row.get('runId',group)
            group=representatives.setdefault(run,group)
            step=row.get('step',discovery.step_of(path))
            key=step if step is not None else name
            slots=groups.setdefault(group,{})
            existing=slots.get(key)
            value=dict(updated=saved_time(path),bytes=size)
            if not existing or existing['bytes'] is None:slots[key]=value
    items=[dict(updated=max((r['updated'] for r in slots.values()),default=0),path=p,name=Path(p).name,count=len(slots),
                bytes=sum(r['bytes'] or 0 for r in slots.values()),unmeasured=sum(r['bytes'] is None for r in slots.values()))
           for p,slots in groups.items()]
    return sorted(items,key=lambda row:(-row['updated'],row['path']))


def training_locations(home):
    records={r['path']:r for r in discovery.snapshot(home)['items']}
    result=defaultdict(list)
    representatives={}
    for parent,names in checkpoint_groups(home).items():
        for name in names:
            path=parent/name
            row=records.get(str(path),{})
            if row.get('attribution')=='unconfirmed':continue
            group=row.get('group',str(discovery.training_root(path)))
            group=representatives.setdefault(row.get('runId',group),group)
            result[Path(group)].append(path)
    return result


def checkpoint_detail(home, group, safe):
    parent=Path(group)
    groups=checkpoint_groups(home)
    if parent not in groups:
        raise ValueError('Unknown training output')
    rows=[]
    parent_state=None
    for name,size in groups[parent].items():
        path=parent/name
        record=next((r for r in discovery.snapshot(home)['items'] if r['path']==str(path)),{})
        step=record.get('step',discovery.step_of(path))
        source=path/'trainer_state.json'
        # Only the two fixed trainer-state locations of a registered group are read here.
        def metadata_path(p):
            resolved=p.resolve(strict=True)
            if resolved==p and p.name=='trainer_state.json' and (p.parent==parent or p.parent==path):return resolved
            return safe(p)
        state=read_state(source,metadata_path)
        if not state:
            source=parent/'trainer_state.json'
            if parent_state is None:
                parent_state=read_state(source,metadata_path)
            state=parent_state
        own_state=source.parent==path
        rows.append(dict(updated=saved_time(path),name=name,path=str(path),bytes=size,present=path.exists(),
                         source=str(source) if state else None,**checkpoint_metrics(state,step,own_state)))
    return sorted(rows,key=lambda row:(row['updated'],row['step'] if row['step'] is not None else -1),reverse=True)

def lookup_command(job_id):
    for job in cluster()['jobs']:
        if job['id']==job_id:return command_details(job)
    raise ValueError('作业已离开当前队列')
