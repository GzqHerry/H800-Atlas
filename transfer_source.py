"""Read a queued checkpoint through its owner's authenticated SSH session."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import stat
import sys
import threading
import time

import grus
import nas


def serve(jid):
    if not re.fullmatch('[a-f0-9]{32}',jid):raise ValueError('Invalid job ID')
    record=nas.JOBS/(jid+'.json')
    if record.is_symlink() or record.stat().st_uid!=os.getuid():raise PermissionError('Invalid job owner')
    job=json.loads(record.read_text())
    if job['id']!=jid or not job['meta'].get('gatewayRelay'):raise ValueError('Not a relay job')
    source=Path(job['source']);path=source.resolve(strict=True)
    if source.is_symlink() or str(path)!=job['meta']['resolved']:raise ValueError('源路径已改变')
    mode=job['meta']['payloadMode']
    mutex=threading.Lock();commands=queue.Queue()
    def update(state,**fields):
        with mutex:
            if state!='失败':job.pop('error',None)
            job.update(state=state,**fields);nas.write_job(job)
    def input_loop():
        try:
            for line in sys.stdin.buffer:
                command=json.loads(line)
                if command.get('op')=='update':
                    allowed={'state','percent','bytes','processedBytes','destination','verified','error','grusSource','grusPayload','grusStamp'}
                    fields={k:v for k,v in command.items() if k in allowed};state=fields.pop('state',job['state'])
                    update(state,**fields)
                else:commands.put(command)
        finally:commands.put(None)
    threading.Thread(target=input_loop,daemon=True).start()
    def send(value):
        sys.stdout.buffer.write(json.dumps(value).encode()+b'\n');sys.stdout.buffer.flush()
    def inventory():return grus.payload_files(path,mode)
    def checked_file(name,entry):
        file=path/name if path.is_dir() else path
        fd=os.open(file,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        st=os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)!=entry:
            os.close(fd);raise ValueError('源文件在传输期间改变')
        return os.fdopen(fd,'rb')
    key=hashlib.sha256(os.fsencode(job['meta']['resolved'])).hexdigest()
    with (nas.JOBS/('source-'+key+'.lock')).open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_SH)
        initial,dirs=inventory();files={};size=sum(v[2] for v in initial.values())
        update('计算 SHA-256',bytes=size,processedBytes=0)
        last=0;processed=0
        for name,entry in initial.items():
            h=hashlib.sha256()
            with checked_file(name,entry) as stream:
                for block in iter(lambda:stream.read(8*1024*1024),b''):
                    h.update(block);processed+=len(block)
                    if time.monotonic()-last>2:
                        update('计算 SHA-256',processedBytes=processed);last=time.monotonic()
            files[name]=dict(size=entry[2],sha256=h.hexdigest())
        if inventory()!=(initial,dirs):raise ValueError('源文件在校验期间改变')
        task,source_key=grus.source_keys(source)
        send(dict(ready=True,user=Path.home().name,uid=os.getuid(),source=str(source),node=os.uname().nodename.lower(),
                  taskKey=task,sourceKey=source_key,sourceStamp=grus.source_stamp(initial),files=files,directories=dirs,
                  payloadMode=mode,format=job['meta'].get('format'),artifactKind='file' if path.is_file() else 'directory',bytes=size))
        while True:
            command=commands.get()
            if command is None:raise ConnectionError('上传连接已断开，请重试')
            if command.get('op')=='file':
                name=command['name'];entry=initial[name]
                with checked_file(name,entry) as stream:
                    send(dict(file=name,size=entry[2]))
                    remaining=entry[2]
                    while remaining:
                        block=stream.read(min(8*1024*1024,remaining))
                        if not block:raise ValueError('源文件大小发生改变')
                        sys.stdout.buffer.write(block);remaining-=len(block)
                    sys.stdout.buffer.flush()
                if inventory()[0].get(name)!=entry:raise ValueError('源文件在上传期间改变')
                send(dict(sent=name))
            elif command.get('op')=='finish':
                if inventory()!=(initial,dirs):raise ValueError('源 checkpoint 在上传期间改变')
                send(dict(stable=True))
            elif command.get('op')=='close':return
            else:raise ValueError('Unknown transfer command')


if __name__=='__main__':
    try:serve(sys.argv[1])
    except Exception as error:
        # A failure may occur inside a binary frame. Closing SSH makes truncation explicit.
        try:
            path=nas.JOBS/(sys.argv[1]+'.json');job=json.loads(path.read_text())
            job.update(state='失败',error=str(error)[:300]);nas.write_job(job)
        except Exception:pass
        print(str(error)[:300],file=sys.stderr);sys.exit(1)
