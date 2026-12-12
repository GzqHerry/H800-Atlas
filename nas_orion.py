"""Orion NAS transport using the authenticated user's SSH identity and a pinned host key."""
import inspect
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time

HOST='public@172.30.80.1'
ROOT='/mnt/orion/data/public'
_status=None


def ssh():
    import nas
    return ['ssh','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes',
            '-o','UserKnownHostsFile='+str(Path(__file__).with_name('orion.known_hosts')),
            '-o','ConnectTimeout=6','-o','ServerAliveInterval=15','-o','ServerAliveCountMax=3',
            '-i',str(nas.HOME/'.ssh/id_ed25519')]


def execute(script,params,timeout=45):
    result=subprocess.run([*ssh(),HOST,'python3 -c '+shlex.quote(script)],
                          input=json.dumps(params),text=True,capture_output=True,check=True,timeout=timeout)
    return json.loads(result.stdout)


def status():
    global _status
    import nas
    key=str(nas.HOME)
    if _status and _status[0]==key and time.monotonic()-_status[1]<30:return dict(_status[2])
    result=dict(available=False,writable=False,note='当前账号尚未建立 Orion NAS SSH 连接')
    if (nas.HOME/'.ssh/id_ed25519').is_file():
        try:
            result=execute("import json,os,shutil;from pathlib import Path;q=json.load(__import__('sys').stdin);p=Path(q['root']);u=shutil.disk_usage(p);print(json.dumps(dict(available=p.is_dir(),writable=os.access(p,os.W_OK|os.X_OK),free=u.free,total=u.total,note='')))",dict(root=ROOT),timeout=12)
        except (OSError,ValueError,subprocess.SubprocessError):
            result['note']='当前账号无法连接 Orion NAS，请检查 SSH 授权与网络'
    _status=key,time.monotonic(),result
    return dict(result)


def destination_path(value):
    path=Path(value)
    if not path.is_absolute() or Path(ROOT) not in path.parents or '..' in path.parts:
        raise ValueError('超出 Orion NAS 归档目录')
    return str(path)


def signatures(paths):
    import nas
    checked=[destination_path(p) for p in paths]
    script='import json,os,hashlib,sys\nfrom pathlib import Path\n'+inspect.getsource(nas.source_signature)+'''\nq=json.load(sys.stdin);out={}
for value in q:
    try:
        p=Path(value)
        if p.resolve()!=p:continue
        signature,size=source_signature(p)
        out[value]=dict(signature=signature,bytes=size,kind='file' if p.is_file() else 'directory')
    except (OSError,ValueError):pass
print(json.dumps(out))
'''
    return execute(script,checked)


def proofs():
    import nas,nas_reconcile
    rows=[]
    for p in nas_reconcile.receipts_dir().glob('*.json'):
        try:
            if p.is_symlink() or p.stat().st_uid!=os.getuid():continue
            row=json.loads(p.read_text())
            if row.get('store')!='NAS-Orion':continue
            source=Path(row['source'])
            if source.exists() and nas.cleanup_identity(source)!=row['sourceIdentity']:continue
            destination_path(row['destination']);rows.append(row)
        except (OSError,ValueError,KeyError,TypeError):continue
    if not rows:return []
    current=signatures([r['destination'] for r in rows])
    return [r for r in rows if current.get(r['destination'],{}).get('signature')==r['destinationSignature']]


def remote(action,**params):
    import nas
    if not status()['available']:raise OSError(status()['note'])
    script=nas.REMOTE
    if action=='checkpoints' and params.get('identities'):
        script=Path(__file__).with_name('task_metadata.py').read_text()+'\n'+script
    if action=='checkpoint-metrics':
        script=Path(__file__).with_name('checkpoint_state.py').read_text()+'\n'+script
    old_roots=sorted({r['destination'].split('/checkpoints/')[0] for r in nas.legacy_copies() if '/checkpoints/' in r['destination']})
    verified=proofs() if action in ('checkpoints','checkpoint-metrics') else []
    result=execute(script,dict(action=action,root=ROOT,user=nas.HOME.name,legacyRoots=old_roots,
                              registeredCopies=verified,requireProof=True,**params))
    if action=='checkpoints':
        valid={r['destination']:r for r in verified}
        unique={}
        for row in result:
            proof=valid.get(row['destination'])
            if proof and proof['source']!=row['source']:continue
            row.update(store='NAS-Orion',verified=bool(proof),previouslyVerified=True)
            if proof:row['sourceIdentity']=proof['sourceIdentity']
            unique[(row['source'],row['destination'])]=row
        return list(unique.values())
    return result


def endpoints(source,destination):
    suffix='/' if Path(source).is_dir() else ''
    return ['-e',shlex.join(ssh()),str(source)+suffix,HOST+':'+destination_path(destination)+suffix]


def verify(source,destination,update=lambda *a,**k:None):
    import nas,nas_reconcile,checkpoint_discovery as discovery,hashlib
    source=Path(source);destination=destination_path(destination)
    if source.is_symlink() or source.resolve()!=source or source.stat().st_uid!=os.getuid() or discovery.storage(source)=='NAS':
        raise ValueError('来源不是当前账号的 H800 实际 checkpoint')
    identity=nas.cleanup_identity(source);_,size=nas.source_signature(source,cleanup=True)
    before=signatures([destination]).get(destination)
    if not before or before['kind']!=('file' if source.is_file() else 'directory'):raise ValueError('Orion 副本不存在或类型不匹配')
    cmd=['rsync','-rl','--protect-args','--checksum','--dry-run','--delete','-ii','--outbuf=L','--out-format=%i|%l',*endpoints(source,destination)]
    if not nas.compare_cleanup_copy(cmd,size,update):raise ValueError('Orion 与 H800 的内容或文件清单不一致')
    if nas.cleanup_identity(source)!=identity or signatures([destination]).get(destination)!=before:
        raise ValueError('核验过程中源文件或 Orion 副本发生变化')
    row=dict(source=str(source),destination=destination,store='NAS-Orion',bytes=size,verified=True,
             updated=int(time.time()),sourceIdentity=identity,destinationSignature=before['signature'])
    key=hashlib.sha256(json.dumps(['NAS-Orion',str(source),destination]).encode()).hexdigest()
    discovery.atomic(nas_reconcile.receipts_dir()/(key+'.json'),row)
    return row
