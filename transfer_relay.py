"""Gateway-owned transfer jobs using authenticated SSH channels, never user passwords."""
import fcntl
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

import grus
import tianji


def records():
    return Path('/run/user')/str(os.getuid())/'h800-atlas-relays'


def save(path,value):
    with tempfile.NamedTemporaryFile(mode='w',dir=path.parent,delete=False) as f:
        try:
            json.dump(value,f);f.flush();os.chmod(f.name,0o600);os.replace(f.name,path)
        finally:Path(f.name).unlink(missing_ok=True)


def active(directory):
    for path in records().glob('*.json'):
        try:
            cfg=json.loads(path.read_text())
            if cfg.get('session')==str(directory) and cfg.get('state') in ('queued','running') and time.time()-cfg['started']<24*3600:
                return True
        except (OSError,ValueError,KeyError):pass
    return False


def failed_jobs(user):
    result=[]
    for path in records().glob('*.json'):
        try:
            cfg=json.loads(path.read_text())
            if cfg.get('user')==user and cfg.get('state')=='failed':result.append(cfg['id'])
        except (OSError,ValueError,KeyError):pass
    return result


def status(jid,user):
    if not isinstance(jid,str) or not re.fullmatch('[a-f0-9]{32}',jid):return None
    path=records()/(jid+'.json')
    try:
        cfg=json.loads(path.read_text())
        if cfg.get('user')!=user:return None
        if cfg.get('state') in ('queued','running') and time.time()-cfg['started']>30:
            result=subprocess.run(['systemctl','--user','show','h800-atlas-transfer-'+jid+'.service','-p','ActiveState','--value'],capture_output=True,text=True,timeout=3)
            if result.returncode==0 and result.stdout.strip() not in ('active','activating','reloading'):
                cfg.update(state='failed',error='后台传输进程已退出，请重试');save(path,cfg)
        return cfg
    except (OSError,ValueError,subprocess.SubprocessError):return None


def launch(worker,job,release):
    jid=job['id']
    if not re.fullmatch('[a-f0-9]{32}',jid):raise ValueError('Invalid job ID')
    folder=records();folder.mkdir(mode=0o700,exist_ok=True)
    path=folder/(jid+'.json')
    cfg=dict(id=jid,user=worker.user,node=worker.node,source=job['source'],meta=job['meta'],
             target=job['action'].removeprefix('upload-').title(),ssh=worker.base,session=str(worker.directory),
             release=str(release),started=time.time(),state='queued')
    cfg['target']={'grus':'Grus','tianji':'Tianji','agx':'AGX'}[job['action'].removeprefix('upload-')]
    save(path,cfg)
    result=subprocess.run(['systemd-run','--user','--quiet','--collect','--unit=h800-atlas-transfer-'+jid,
        '--property=UMask=0077','--property=RuntimeMaxSec=86400','--',sys.executable,'-E','-s','-B',
        str(Path(release)/'transfer_relay.py'),str(path)],capture_output=True,timeout=10)
    if result.returncode:
        cfg['state']='failed';save(path,cfg);raise OSError('后台传输服务启动失败')


def message(stream):
    line=stream.readline(32*1024*1024)
    if not line or not line.endswith(b'\n'):raise ConnectionError('传输连接中断，副本未确认完成')
    value=json.loads(line)
    if value.get('error'):raise RuntimeError(value['error'])
    return value


def run(cfg,*,source_command=None,target_command=None):
    base=cfg['ssh']
    command=source_command or [base[0],'-oBatchMode=yes',*base[1:],
        '/usr/bin/python3 -E -s -B -u '+shlex.quote(str(Path(cfg['release'])/'transfer_source.py'))+' '+cfg['id']]
    source=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    target=None
    def source_send(**command):
        source.stdin.write(json.dumps(command).encode()+b'\n');source.stdin.flush()
    def update(state,**fields):source_send(op='update',state=state,**fields)
    try:
        plan=message(source.stdout)
        if not plan.get('ready') or plan['user']!=cfg['user'] or plan['node']!=cfg['node'] or plan['source']!=cfg['source']:
            raise PermissionError('来源节点、路径或账号与上传授权不匹配')
        group=cfg['meta'].get('grusTask') if cfg['target']=='Grus' else None
        group=group or grus.deployment_task(Path(cfg['source']),cfg['user'],plan['node'])
        grant_root=tianji.grant_dir();grant_root.mkdir(mode=0o700,exist_ok=True)
        with (grant_root/('transfer-'+cfg['target'].lower()+'.lock')).open('a+') as lock:
            while True:
                try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);break
                except BlockingIOError:update('等待目标通道');time.sleep(5)
            update('准备目标',bytes=plan['bytes'],percent=0,processedBytes=0)
            if target_command is None:
                host,ssh=grus.connection(cfg['target'])
                script=Path(__file__).with_name('transfer_receiver.py').read_text()
                target_command=[*ssh,host,'python3 -u -c '+shlex.quote(script)]
            target=subprocess.Popen(target_command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            request=dict(plan,id=cfg['id'],target=cfg['target'],group=group,name=Path(cfg['source']).name)
            target.stdin.write(json.dumps(request).encode()+b'\n');target.stdin.flush()
            ready=message(target.stdout)
            if not ready.get('ready'):raise ValueError('目标未准备好')
            update('校验中' if ready['done'] else '传输中',destination=ready['destination'])
            total=0;last=0
            if not ready['done']:
                for name,record in plan['files'].items():
                    source_send(op='file',name=name)
                    header=message(source.stdout)
                    if header!={'file':name,'size':record['size']}:raise ValueError('源文件与清单不一致')
                    remaining=record['size']
                    while remaining:
                        block=source.stdout.read(min(1024*1024,remaining))
                        if not block:raise ConnectionError('源节点文件流中断')
                        target.stdin.write(block);remaining-=len(block);total+=len(block)
                        if time.monotonic()-last>2:
                            update('传输中',processedBytes=total,percent=min(99,int(total*100/max(1,plan['bytes']))));last=time.monotonic()
                    target.stdin.flush()
                    if message(source.stdout)!={'sent':name} or message(target.stdout)!={'received':name}:
                        raise ValueError('文件传输确认不一致')
            source_send(op='finish')
            if message(source.stdout)!={'stable':True}:raise ValueError('源 checkpoint 已改变')
            update('校验中',processedBytes=plan['bytes'])
            target.stdin.write(b'{"commit":true}\n');target.stdin.flush()
            result=message(target.stdout)
            if not result.get('complete') or not result.get('verified'):raise ValueError('目标校验未完成')
            target.stdin.close()
            if target.wait(timeout=15):raise RuntimeError('目标发布失败')
            update('完成',percent=100,bytes=plan['bytes'],verified=True,grusSource=plan['sourceKey'],
                   grusPayload=result['payload'],grusStamp=plan['sourceStamp'])
            source_send(op='close');source.stdin.close()
            if source.wait(timeout=15):raise RuntimeError('源节点确认失败')
            return result
    except Exception as error:
        try:update('失败',error=str(error)[:300]);source_send(op='close')
        except (OSError,ValueError):pass
        raise
    finally:
        for child in (target,source):
            if child is None:continue
            if child.stdin and not child.stdin.closed:
                try:child.stdin.close()
                except BrokenPipeError:pass
            try:child.wait(timeout=10)
            except subprocess.TimeoutExpired:child.terminate();child.wait(timeout=10)
            if child.stdout:child.stdout.close()


def cleanup_session(cfg):
    directory=Path(cfg['session'])
    if (directory/'session.json').exists() or active(directory):return
    root=Path('/run/user')/str(os.getuid())
    if directory.parent!=root or not directory.name.startswith('h800-atlas-session-'):return
    base=cfg['ssh']
    subprocess.run([*base[:-1],'-O','exit',base[-1]],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5)
    if directory.exists() and directory.resolve()==directory:shutil.rmtree(directory)


if __name__=='__main__':
    os.umask(0o077)
    path=Path(sys.argv[1]);cfg=json.loads(path.read_text())
    try:
        cfg['state']='running';save(path,cfg);run(cfg);cfg['state']='complete'
    except Exception as error:
        cfg.update(state='failed',error=str(error)[:300])
    finally:
        save(path,cfg)
        try:cleanup_session(cfg)
        except (OSError,subprocess.SubprocessError):pass
    sys.exit(1 if cfg['state']=='failed' else 0)
