"""Read inference checkpoint metadata on the Grus host. No weight tensors are read."""
import hashlib
import json
import os
import re
import socket
import sys
from pathlib import Path


CHECKPOINT = re.compile(r'(?:checkpoint-|global_step_)?[0-9]+')
ROOT = Path('/mnt/data0/arx_ckpts')


def read_checkpoint(folder):
    transfer_marker=folder/'.atlas-transfer-source.json'
    if transfer_marker.is_file() and not transfer_marker.is_symlink():
        return read_transfer(folder,transfer_marker)
    files = {p.name: p.stat().st_size for p in folder.iterdir()
             if not p.is_symlink() and p.is_file()}
    if not files.get('config.json'):
        return None
    for weight in ('model.safetensors', 'pytorch_model.bin'):
        if files.get(weight):
            break
        index = weight + '.index.json'
        if files.get(index):
            shards = json.loads((folder / index).read_text()).get('weight_map')
            if isinstance(shards, dict) and shards and all(files.get(name) for name in set(shards.values())):
                break
    else:
        return None
    marker = folder / '.atlas-grus-source.json'
    row = dict(destination=str(folder), bytes=sum(v for k,v in files.items() if k != marker.name),
               updated=int(folder.stat().st_mtime))
    task_file = folder.parent / '.atlas-grus-task'
    if task_file.is_file() and not task_file.is_symlink():
        row['taskKey'] = task_file.read_text().strip()
    if marker.exists():
        row['hasSourceRecord'] = True
    if not marker.is_file() or marker.is_symlink():
        return row
    try:
        record = json.loads(marker.read_text())
        manifest = record['files']
        if (record['schema'] != 1 or record['destination'] != str(folder)
                or not task_file.is_file() or task_file.is_symlink()
                or task_file.read_text() != record['taskKey']
                or set(manifest) != set(files) - {marker.name}
                or not all(re.fullmatch('[0-9a-f]{64}',record[k]) for k in ('sourceKey','payload','sourceStamp'))
                or hashlib.sha256(json.dumps(manifest,sort_keys=True).encode()).hexdigest() != record['payload']):
            return row
        for name, item in manifest.items():
            st = (folder / name).stat()
            if (item['size'] != st.st_size or
                    record['stats'][name] != [st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns]):
                return row
        row.update({k:record[k] for k in ('taskKey','sourceKey','payload','sourceStamp')})
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return row


def read_transfer(folder,marker):
    """Inspect source-bound receipts for both inference and native training payloads."""
    try:
        record=json.loads(marker.read_text());files=record['files']
        task=folder.parent/'.atlas-grus-task'
        if (record['schema']!=2 or record.get('package')!=str(folder) or task.is_symlink()
                or task.read_text()!=record['taskKey'] or not files):return None
        actual={};directories=set()
        for directory,dirs,names in os.walk(folder,followlinks=False):
            if any((Path(directory)/n).is_symlink() for n in dirs):return None
            directories.update((Path(directory)/n).relative_to(folder).as_posix() for n in dirs)
            for name in names:
                path=Path(directory)/name;rel=path.relative_to(folder).as_posix()
                if rel==marker.name:continue
                if path.is_symlink() or not path.is_file():return None
                st=path.stat();actual[rel]=[st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns]
        if set(actual)!=set(files) or actual!=record['stats']:return None
        if directories!=set(record.get('directories',[])):return None
        if hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()!=record['payload']:return None
        if not all(re.fullmatch('[a-f0-9]{64}',record[k]) for k in ('sourceKey','taskKey','payload','sourceStamp')):return None
        destination=folder/folder.name if record.get('artifactKind')=='file' else folder
        if record['destination']!=str(destination):return None
        return dict(destination=str(destination),package=str(folder),bytes=sum(v['size'] for v in files.values()),
                    updated=int(folder.stat().st_mtime),hasSourceRecord=True,
                    **{k:record[k] for k in ('taskKey','sourceKey','payload','sourceStamp','payloadMode','format','artifactKind')})
    except (OSError,ValueError,KeyError,TypeError):return None


def inventory(store='Grus'):
    hostname, root = {'Grus': ('grus', ROOT), 'Tianji': ('marvin-thor', Path('/WD/tianji/models')), 'AGX': ('agilex', Path('/home/agilex/ckpts'))}[store]
    if socket.gethostname().split('.')[0].lower() != hostname:
        raise ValueError('Unexpected host')
    rows = []
    partial = False
    for parent in root.iterdir():
        if parent.name.startswith('.') or parent.is_symlink() or not parent.is_dir():
            continue
        try:
            folders = [parent] if CHECKPOINT.fullmatch(parent.name) else parent.iterdir()
            for folder in folders:
                if (CHECKPOINT.fullmatch(folder.name) or (folder/'.atlas-grus-source.json').is_file() or (folder/'.atlas-transfer-source.json').is_file()) and not folder.is_symlink() and folder.is_dir():
                    try:
                        row = read_checkpoint(folder)
                        if row:
                            rows.append(row)
                        else:
                            partial = True
                    except (OSError, ValueError, TypeError, AttributeError):
                        partial = True
        except OSError:
            partial = True
    return dict(items=rows, partial=partial, writable=os.access(root,os.W_OK|os.X_OK))


if __name__ == '__main__':
    print(json.dumps(inventory(sys.argv[1] if len(sys.argv)>1 else 'Grus')))
