"""Recover source-bound receipts for existing mounted NAS copies, without deleting data."""
import hashlib
import json
import os
from pathlib import Path
import time

import nas
import checkpoint_discovery as discovery


def receipts_dir():
    return nas.HOME/'.local/share/h800-atlas/nas-receipts'


def revision():
    entries=[]
    for path in receipts_dir().glob('*.json'):
        try:entries.append((path.name,path.stat().st_mtime_ns,path.stat().st_size))
        except OSError:continue
    return hashlib.sha256(json.dumps(sorted(entries)).encode()).hexdigest()[:16]


def verify(source, destination, update=lambda *a,**k:None):
    source=Path(source);destination=Path(nas.destination_path(destination))
    if source.is_symlink() or source.resolve()!=source or source.stat().st_uid!=os.getuid() or discovery.storage(source)=='NAS':
        raise ValueError('来源不是当前账号的 H800 实际 checkpoint')
    if source.is_file()!=destination.is_file() or source.is_dir()!=destination.is_dir():
        raise ValueError('NAS 副本的文件类型不匹配')
    identity=nas.cleanup_identity(source)
    signature,size=nas.source_signature(source,cleanup=True)
    dest_signature=nas.source_signature(destination)[0]
    suffix='/' if source.is_dir() else ''
    cmd=['rsync','-rl','--protect-args','--checksum','--dry-run','--delete','-ii','--outbuf=L',
         '--out-format=%i|%l',str(source)+suffix,str(destination)+suffix]
    if not nas.compare_cleanup_copy(cmd,size,update):raise ValueError('NAS 与 H800 的文件内容或清单不一致')
    if nas.cleanup_identity(source)!=identity or nas.source_signature(destination)[0]!=dest_signature:
        raise ValueError('核验过程中源文件或 NAS 副本发生变化')
    row=dict(source=str(source),destination=str(destination),bytes=size,verified=True,store='NAS',
             updated=int(time.time()),sourceIdentity=identity,destinationSignature=dest_signature,
             verification='rsync --checksum; complete file list; stable source and destination')
    key=hashlib.sha256(json.dumps([row['source'],row['destination']]).encode()).hexdigest()
    discovery.atomic(receipts_dir()/(key+'.json'),row)
    return row


def verified_receipts():
    rows=[]
    for path in receipts_dir().glob('*.json'):
        try:
            if path.is_symlink() or path.stat().st_uid!=os.getuid():continue
            row=json.loads(path.read_text())
            destination=Path(nas.destination_path(row['destination']))
            if nas.source_signature(destination)[0]!=row['destinationSignature']:continue
            source=Path(row['source'])
            if source.exists() and nas.cleanup_identity(source)!=row['sourceIdentity']:continue
            rows.append(row)
        except (OSError,ValueError,KeyError,TypeError):continue
    return rows


def candidates(home, records):
    """Mirror-relative paths or saved output paths nominate copies; only checksum proves them."""
    roots=[Path(p).resolve() for p in discovery.personal_roots(home) if discovery.storage(Path(p))!='NAS']
    nas_roots=[Path(p) for p in discovery.personal_roots(home) if discovery.storage(Path(p))=='NAS']
    pairs={}
    originals={r['path']:r for r in records if r.get('localStore')!='NAS'}
    for row in originals.values():
        source=Path(row['path'])
        if not source.exists() or source.is_symlink() or source.stat().st_uid!=os.getuid():continue
        for root in roots:
            if root not in source.parents:continue
            relative=source.relative_to(root)
            for base in nas_roots:
                dest=base/relative
                if dest.exists() and dest.resolve()==dest:
                    pairs[(str(source),str(dest))]=dict(source=str(source),destination=str(dest),evidence='personal-root-relative mirror')
    for row in records:
        if row.get('localStore')!='NAS' or not row.get('originEvidence'):continue
        source=str(Path(row['group'])/row['name'])
        if source in originals:
            pairs[(source,row['path'])]=dict(source=source,destination=row['path'],evidence=row['originEvidence'])
    # Never checksum a complete training tree and all nested checkpoints a second time.
    sources={Path(s) for s,d in pairs}
    return [r for (s,d),r in pairs.items() if not any(Path(s) in child.parents for child in sources)]


if __name__=='__main__':
    import concurrent.futures,sys
    os.umask(0o077)
    items=json.loads(Path(sys.argv[1]).read_text())
    report=Path(sys.argv[2]);results=[]
    def run(item):
        try:return dict(verify(item['source'],item['destination']),state='verified')
        except Exception as exc:return dict(item,state='failed',error=str(exc))
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        for result in pool.map(run,items):
            results.append(result);discovery.atomic(report,results)
            print(json.dumps(dict(done=len(results),total=len(items),state=result['state'],source=result['source'])),flush=True)
