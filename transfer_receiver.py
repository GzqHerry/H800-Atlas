"""Framed SSH receiver. Executed on a destination host, without Atlas imports."""
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import socket
import sys

MARKER='.atlas-transfer-source.json'
TARGETS={'Grus':('grus','/mnt/data0/arx_ckpts'),'Tianji':('marvin-thor','/WD/tianji/models'),
         'AGX':('agilex','/home/agilex/ckpts')}


def send(**value):
    print(json.dumps(value),flush=True)


def relative(name):
    p=PurePosixPath(name)
    if not name or p.is_absolute() or any(v in ('','..','.') for v in name.split('/')) or '\\' in name:
        raise ValueError('Invalid payload path')
    if name==MARKER:raise ValueError('Reserved transfer receipt name')
    return p


def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(8*1024*1024),b''):h.update(block)
    return h.hexdigest()


def receive(stream):
    q=json.loads(stream.readline(16*1024*1024))
    hostname,directory=TARGETS[q['target']]
    if socket.gethostname().split('.')[0].lower()!=hostname:raise ValueError('Unexpected SSH host')
    root=Path(directory)
    for name in (q['group'],q['name']):
        if len(relative(name).parts)!=1 or name.startswith('.'):raise ValueError('Invalid destination')
    if not re.fullmatch('[a-f0-9]{32}',q['id']):raise ValueError('Invalid transfer ID')
    if not all(re.fullmatch('[a-f0-9]{64}',q[k]) for k in ('taskKey','sourceKey','sourceStamp')):
        raise ValueError('Invalid source identity')
    files=q['files'];directories=q.get('directories',[])
    if not files or len(files)>100000:raise ValueError('Invalid file count')
    for name,record in files.items():
        relative(name)
        if type(record['size']) is not int or record['size']<0 or not re.fullmatch('[a-f0-9]{64}',record['sha256']):
            raise ValueError('Invalid file metadata')
    for name in directories:relative(name)
    parent=root/q['group'];final=parent/q['name'];stage=parent/('.'+q['name']+'.atlas-'+q['id'])
    if not root.is_dir():raise ValueError('Destination volume unavailable')
    for p in (root,parent,final,stage):
        if p.resolve()!=p:raise ValueError('Destination contains symlink')
    fd=os.open(root,os.O_RDONLY)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX)
        if not parent.exists():
            import tempfile
            temporary=Path(tempfile.mkdtemp(prefix='.atlas-task-',dir=root))
            try:
                (temporary/'.atlas-grus-task').write_text(q['taskKey'])
                temporary.chmod(0o755);temporary.rename(parent)
            finally:
                if temporary.exists():shutil.rmtree(temporary)
        marker=parent/'.atlas-grus-task'
        if marker.is_symlink() or marker.read_text()!=q['taskKey']:
            raise ValueError('目标任务目录来源不同，已保留现有文件')
    finally:os.close(fd)
    payload=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()
    destination=final/q['name'] if q.get('artifactKind')=='file' else final
    def verify(folder):
        actual=set();actual_dirs=set()
        for directory,dirs,names in os.walk(folder,followlinks=False):
            for name in dirs:
                if (Path(directory)/name).is_symlink():raise ValueError('Unexpected directory link')
                actual_dirs.add((Path(directory)/name).relative_to(folder).as_posix())
            for name in names:
                path=Path(directory)/name;rel=path.relative_to(folder).as_posix()
                if rel==MARKER:continue
                if path.is_symlink() or not path.is_file():raise ValueError('Unexpected payload file')
                actual.add(rel)
        if actual!=set(files):raise ValueError('Destination file list differs')
        if actual_dirs!=set(directories):raise ValueError('Destination directory list differs')
        for name,record in files.items():
            path=folder/name
            if path.stat().st_size!=record['size'] or digest(path)!=record['sha256']:
                raise ValueError('Checksum differs: '+name)
    def receipt(folder):
        stats={}
        for name in files:
            st=(folder/name).stat();stats[name]=[st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns]
        return dict(schema=2,taskKey=q['taskKey'],sourceKey=q['sourceKey'],sourceStamp=q['sourceStamp'],
                    payload=payload,files=files,stats=stats,directories=directories,destination=str(destination),
                    package=str(final),payloadMode=q['payloadMode'],format=q.get('format'),artifactKind=q.get('artifactKind'))
    created=False
    try:
        done=final.exists()
        if done:
            marker=final/MARKER
            if marker.is_symlink() or not marker.is_file():raise ValueError('目标已有未确认副本，已保留原文件')
            stored=json.loads(marker.read_text())
            if (stored.get('sourceKey')!=q['sourceKey'] or stored.get('payload')!=payload or stored.get('files')!=files
                    or stored.get('payloadMode')!=q['payloadMode'] or stored.get('artifactKind')!=q.get('artifactKind')
                    or set(stored.get('directories',[]))!=set(directories)):
                raise ValueError('目标已有不同来源或内容，已保留原文件')
        else:
            if shutil.disk_usage(root).free<sum(r['size'] for r in files.values()):raise ValueError(q['target']+' 可用空间不足')
            stage.mkdir(mode=0o700);created=True
            for name in directories:(stage/name).mkdir(mode=0o700,parents=True,exist_ok=True)
        send(ready=True,done=done,destination=str(destination))
        if not done:
            for name,record in files.items():
                path=stage/name;path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
                h=hashlib.sha256();remaining=record['size']
                with path.open('xb') as output:
                    while remaining:
                        block=stream.read(min(8*1024*1024,remaining))
                        if not block:raise EOFError('源节点传输中断，副本未发布')
                        output.write(block);h.update(block);remaining-=len(block)
                    output.flush();os.fsync(output.fileno())
                if h.hexdigest()!=record['sha256']:raise ValueError('Transfer checksum differs: '+name)
                send(received=name)
        if json.loads(stream.readline(1024))!={'commit':True}:raise ValueError('Source verification not confirmed')
        verify(final if done else stage)
        fd=os.open(parent,os.O_RDONLY)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX)
            if not done:
                if final.exists():raise ValueError('目标在传输期间已被创建，已保留现有文件')
                (stage/MARKER).write_text(json.dumps(receipt(stage),sort_keys=True))
                stage.chmod(0o755);stage.rename(final)
            send(complete=True,verified=True,destination=str(destination),payload=payload)
        finally:os.close(fd)
    finally:
        if created and stage.exists():shutil.rmtree(stage)


def run(stream):
    return receive(stream)


if __name__=='__main__':
    try:run(sys.stdin.buffer)
    except Exception as error:
        send(error=str(error)[:300]);sys.exit(1)
