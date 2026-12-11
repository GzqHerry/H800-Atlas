"""Permission-bound, resumable checkpoint discovery. Never unpickle or read weights.

The index belongs to the authenticated SSH user. Paths are evidence, not run IDs;
only explicit Atlas run registrations or transfer receipts join different locations.
"""
import argparse
import collections
import fcntl
import hashlib
import itertools
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import threading
import time
import uuid

VERSION = 1
BASES = ('/home', '/workspace', '/data', '/nfs/datasets')
CONTAINERS = {'checkpoints', 'checkpoint', 'ckpts', 'output', 'outputs', 'train', 'training'}
STEP = re.compile(r'(?:checkpoint[-_]|global_step_|step[-_]|iter_)?(\d+)$', re.I)
WEIGHT = re.compile(r'.*\.(?:safetensors|bin|pt|pth|ckpt|distcp)$', re.I)
SINGLE = re.compile(r'(?:.*[_-])?(?:best|last|ema|ep(?:och)?[_-]?\d+|step[_-]?\d+|checkpoint[_-]?\d+)\.(?:pt|pth|ckpt|safetensors)$', re.I)
DENY = re.compile(r'^(?:tests?|fixtures?|__pycache__|node_modules|site-packages|\.git|\.cache|\.ssh|\.venv|venv|wandb|swanlog|datasets?|data|assets|tokenizers?|pretrained|pretrained_models|model_cache|cache|logs?|metrics|traces?|export_diagnostics|diagnostics|latents?|logits|probes?)(?:$|[-_])', re.I)
NOT_RUN = re.compile(r'(?:^|[-_])(?:smoke|fixture|parity|probe|diagnostic|contract|unit[-_]test|configcheck|preflight)(?:$|[-_])', re.I)
SHARED = {'share', 'shared', 'common', 'datasets', 'models', 'lost+found', 'workspace_archive'}
CONFIGS = {'trainer_state.json', 'training_args.json', 'training-config.json', 'resolved_config.yaml', 'config.yaml', 'runtime.yaml', 'args.json', 'submission.json', 'SUBMISSION.json', 'launch_manifest.json', 'golem-run.json', 'checkpoint.json'}
OUTPUT_KEY = re.compile(r'^(?:output_dir|output_path|output_directory|checkpoint_dir|checkpoint_path|save_dir|save_path|ckpt_dir|log_dir|run_dir)$', re.I)
_lock = threading.Lock()
_memory = {}


def document(path, limit=1024*1024):
    try:
        if path.stat().st_size > limit or not path.is_file():
            return {}
        value = json.loads(path.read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, RuntimeError):
        return {}


def atomic(path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as stream:
        try:
            json.dump(value, stream, ensure_ascii=False)
            stream.flush()
            os.replace(stream.name, path)
        finally:
            Path(stream.name).unlink(missing_ok=True)


def canonical(path):
    try:
        return Path(path).resolve(strict=True)
    except (OSError, RuntimeError):
        return None


def excluded(path):
    # Do not reject mount /data itself: only names below the mount/user root.
    return any(DENY.match(p) or NOT_RUN.search(p) for p in path.parts[3:])


def storage(path):
    return 'NAS' if Path('/nfs/datasets') in path.parents else 'H800'


def step_of(path):
    name = path.name if path.is_dir() else path.stem
    match = STEP.fullmatch(name) or re.search(r'(?:step|checkpoint)[-_]?(\d+)$', name, re.I)
    return int(match[1]) if match else None


def training_root(path):
    parent = path.parent
    # Stop at the experiment, never strip arbitrary ancestors or project names.
    while parent.name.lower() in CONTAINERS and len(parent.parts) > 3:
        if (parent/'trainer_state.json').is_file() or (parent/'resolved_config.yaml').is_file():
            break
        parent = parent.parent
    return parent


def has_context(path):
    """Local training metadata corroborates a single-file or generic model payload."""
    for parent in [path, *list(path.parents)[:2]]:
        for name in ('trainer_state.json', 'training_args.json', 'training-config.json', 'resolved_config.yaml',
                     'training_complete.json', 'golem-run.json', 'metrics.jsonl', 'metrics.csv'):
            if (parent/name).is_file():
                return True
    return False


def trainer_summary(path):
    # HF writes global_step/epoch before log_history. Avoid loading multi-MB histories
    # during indexing; the detail endpoint reads the full state only on demand.
    try:
        with path.open('rb') as stream:
            head = stream.read(64*1024).decode('utf-8','replace')
        prefix = head.split('"log_history"', 1)[0]
        return {key: json.loads(value) for key, value in re.findall(
            r'"(global_step|epoch|num_train_epochs)"\s*:\s*(-?\d+(?:\.\d+)?)', prefix)}
    except (OSError, UnicodeError, ValueError):
        return {}


def epoch_series(path):
    containers = [p.name for p in list(path.parents)[:4]]
    if not any(re.search(r'(?:^|[_-])(?:ckpts|checkpoints)$', name, re.I) for name in containers):
        return False
    match = re.fullmatch(r'(.+?)[_-](?:ep(?:och)?[_-]?\d+|ema)\.(pt|pth|ckpt)', path.name, re.I)
    if not match:
        return False
    pattern = re.compile(re.escape(match[1])+r'[_-]ep(?:och)?[_-]?\d+\.'+match[2], re.I)
    with os.scandir(path.parent) as entries:
        return sum(bool(pattern.fullmatch(e.name) and e.is_file()) for e in itertools.islice(entries,4096)) >= 2


def inspect(path, names=None):
    """Return a structural checkpoint record, not a claim of complete backup."""
    path = Path(path)
    if excluded(path):
        return None
    try:
        if path.is_file():
            if not SINGLE.fullmatch(path.name) or path.stat().st_size <= 0 or not (has_context(path.parent) or epoch_series(path)):
                return None
            fmt = 'single-file'
            evidence = [path.name]
        else:
            if names is None:
                with os.scandir(path) as entries:
                    names = {e.name for e in itertools.islice(entries, 4096)}
            payload = {n for n in names if WEIGHT.fullmatch(n) and not re.search(r'optimizer|scheduler|rng|training_args|latent|logit|probe|parameter_ema', n, re.I) and (path/n).is_file() and (path/n).stat().st_size > 0}
            numeric = bool(STEP.fullmatch(path.name))
            state = trainer_summary(path/'trainer_state.json')
            fmt = None
            evidence = []
            if '.metadata' in names and any(n.endswith('.distcp') for n in payload):
                fmt, evidence = 'pytorch-dcp', ['.metadata', *sorted(payload)[:2]]
            elif numeric and (any(n in names for n in ('_CHECKPOINT_METADATA', '_METADATA', 'checkpoint')) or (path/'params'/'_METADATA').is_file()) and any(n in names for n in ('params', 'default', 'state', 'ocdbt.process_0')):
                fmt, evidence = 'orbax', sorted(names & {'_CHECKPOINT_METADATA', '_METADATA', 'checkpoint', 'params', 'default', 'state', 'ocdbt.process_0'})
            elif payload and (state or (path/'trainer_state.json').is_file() or numeric and has_context(path)):
                fmt = 'huggingface' if any(n.endswith('.safetensors') or n.startswith('pytorch_model') for n in payload) else 'pytorch'
                evidence = sorted(payload)[:3] + (['trainer_state.json'] if state else [])
            # Native checkpoints wrap the tensor representation one or two levels down.
            if not fmt and numeric:
                for child in ('actor', 'dcp_checkpoint', 'model_state_dict', *sorted(n for n in names if re.fullmatch(r'pytorch_model_fsdp_\d+',n))):
                    sub = path/child
                    if not sub.is_dir():
                        continue
                    options = [sub, sub/'dcp_checkpoint', sub/'model_state_dict']
                    for option in options:
                        if (option/'.metadata').is_file():
                            with os.scandir(option) as entries:
                                if any(e.name.endswith('.distcp') and e.is_file() for e in itertools.islice(entries, 4096)):
                                    fmt, evidence = 'pytorch-dcp', [str(option.relative_to(path))+'/.metadata']
                                    break
                        if option.is_dir() and (option/'config.json').is_file():
                            with os.scandir(option) as entries:
                                if any(e.name.endswith('.safetensors') and e.is_file() for e in itertools.islice(entries, 4096)):
                                    fmt, evidence = 'rlinf-actor', [str(option.relative_to(path))+'/config.json']
                                    break
                    if fmt:
                        break
                # Megatron iteration wrapper must point to an actual sharded payload.
                if not fmt and 'latest_checkpointed_iteration.txt' in names:
                    for child in sorted(n for n in names if re.fullmatch(r'iter_\d+', n)):
                        nested = inspect(path/child)
                        if nested:
                            fmt, evidence = nested['format'], [child, 'latest_checkpointed_iteration.txt']
                            break
            if not fmt:
                return None
        state = trainer_summary(path/'trainer_state.json') if path.is_dir() else {}
        step = state.get('global_step')
        step = step if type(step) is int and step >= 0 else step_of(path)
        # best/last/EMA are distinct snapshots, not an inferred step zero.
        variant = path.name if path.is_file() else 'native'
        group = path if path.is_dir() and not STEP.fullmatch(path.name) else training_root(path)
        if path.name.startswith('iter_') and STEP.fullmatch(path.parent.name):
            group = training_root(path.parent)
        row = dict(path=str(path), group=str(group), name=path.name, step=step, variant=variant,
                    format=fmt, evidence=evidence, kind='file' if path.is_file() else 'directory',
                    bytes=path.stat().st_size if path.is_file() else None, updated=int(path.stat().st_mtime),
                    localStore=storage(path), present=True, discovery='structural')
        # Saved effective arguments survive exports/backups and identify their original
        # output directory. Do not use model initialization paths or basename matches.
        for folder in (path if path.is_dir() else path.parent, group):
            for config in ('training_args.json', 'args.json'):
                value = document(folder/config).get('output_dir')
                if isinstance(value,str) and Path(value).is_absolute() and len(Path(value).parts)>3:
                    origin = Path(value).resolve()
                    row.update(group=str(origin), originEvidence=str(folder/config))
                    break
            if row.get('originEvidence'):
                break
        copied = any(re.search(r'(?:^|[-_])(?:backups?|exports?|ckpt_pin)(?:$|[-_])',p,re.I) for p in path.parts[3:])
        row['attribution'] = 'unconfirmed' if copied and not row.get('originEvidence') else 'located'
        return row
    except (OSError, RuntimeError):
        return None


def output_hints(text, base):
    """Literal paths only. No shell execution, interpolation, pickle or YAML tags."""
    hints = set()
    for line in text.splitlines():
        if re.search(r'password|secret|token|api[_-]?key', line, re.I):
            continue
        match = re.search(r'(?:--)?(?:output[_-](?:dir|path|directory)|checkpoint[_-](?:dir|path)|save[_-](?:dir|path)|ckpt_dir|run_dir)\b[\s"\x27:=]+([^\s,"\x27]+)', line, re.I)
        saved = re.search(r'(?:saving|saved).*?(?:checkpoint|model).*?\s(?:to|at)\s+["\x27]?([^\s"\x27]+)', line, re.I)
        for m in (match, saved):
            if not m:
                continue
            value = m[1].rstrip('.,;')
            if any(c in value for c in '$`{}<>') or '://' in value:
                continue
            p = Path(value)
            if not p.is_absolute():
                p = base/p
            if len(p.parts) > 3:
                hints.add(str(p))
    return sorted(hints)


def read_hints(path, base):
    try:
        with path.open('rb') as stream:
            raw = stream.read(128*1024)
            length = stream.seek(0, 2)
            if length > len(raw):
                stream.seek(max(len(raw), length-64*1024))
                raw += b'\n' + stream.read(64*1024)
        return output_hints(raw.decode('utf-8', 'replace'), base)
    except OSError:
        return []


def personal_roots(home, bases=BASES, uid=None):
    uid = os.getuid() if uid is None else uid
    roots = {str(home)}
    for base in map(Path, bases):
        roots.add(str(base/home.name))
        # UID aliases are entry points, not evidence that every child is this user's run.
        try:
            with os.scandir(base) as entries:
                for entry in entries:
                    if entry.name.startswith('.') or entry.name in SHARED:
                        continue
                    try:
                        if entry.is_dir() and entry.stat().st_uid == uid:
                            roots.add(entry.path)
                    except OSError:
                        pass
        except OSError:
            pass
    return sorted(roots)


def job_seeds(home, cursor=0, limit=80):
    try:
        result = subprocess.run(['sacct', '-u', home.name, '-X', '-nP', '-S', '2000-01-01', '-o',
                                 'JobID,User,JobName%160,WorkDir%1024,StdOut%1024,AllocTRES%256,SubmitLine%2048'],
                                capture_output=True, text=True, timeout=10, check=True)
    except (OSError, subprocess.SubprocessError):
        return [], cursor, '作业路径暂时无法读取', 0
    jobs = []
    for line in result.stdout.splitlines():
        fields = (line[:-1] if line.endswith('|') else line).split('|',6)
        if len(fields) != 7:
            continue
        jid, user, name, wd, out, allocation, submission = fields
        if user != home.name or not re.fullmatch(r'\d+(?:_\d+)?', jid) or not re.search(r'gres/gpu[^=]*=[1-9]', allocation):
            continue
        jobs.append((jid, name, wd, out, submission))
    jobs.reverse()
    if not jobs:
        return [], 0, '', 0
    start = cursor % len(jobs)
    chosen = (jobs + jobs)[start:start+min(limit, len(jobs))]
    # Cheap complete union of job roots; bounded log/script reads rotate separately.
    seeds = []
    for jid,name,wd,out,submission in jobs:
        if NOT_RUN.search(name):continue
        if Path(wd).is_absolute() and len(Path(wd).parts)>3:seeds.append(wd)
        log=Path(out.replace('%j',jid).replace('%x',name))
        if log.is_absolute() and len(log.parts)>4:seeds.append(str(log.parent))
    deadline = time.monotonic()+3
    consumed = 0
    for jid, name, wd, out, submission in chosen:
        consumed += 1
        if NOT_RUN.search(name):
            continue
        work = Path(wd)
        log = Path(out.replace('%j', jid).replace('%x', name))
        if work.is_absolute() and len(work.parts) > 3:
            seeds.append(str(work))
        if log.is_absolute() and len(log.parts) > 4:
            seeds.append(str(log.parent))
            seeds.extend(read_hints(log, work))
        try:
            tokens=shlex.split(submission)
        except ValueError:
            tokens=[]
        for token in tokens:
            if token.endswith(('.sh','.sbatch')) and not any(c in token for c in '$`'):
                script=Path(token)
                if not script.is_absolute():script=work/script
                if script.is_absolute() and len(script.parts)>3:
                    seeds.extend(read_hints(script,work))
        if time.monotonic() > deadline:
            break
    end=start+consumed
    return list(dict.fromkeys(seeds)), end % len(jobs), '', max(0,len(jobs)-end)


def state_dir(home):
    return home/'.local/share/h800-atlas/discovery'


def registrations(home):
    result = []
    for p in (state_dir(home)/'runs').glob('*.json'):
        data = document(p)
        if data.get('owner') == home.name and data.get('schema') == VERSION and isinstance(data.get('path'), str):
            try:
                uuid.UUID(data['runId'])
                result.append(data)
            except (ValueError, KeyError, TypeError):
                pass
    return result


def register(home, path, run_id=None, job_id=None):
    path = Path(path).expanduser().resolve(strict=True)
    if not path.is_dir() or len(path.parts) < 4 or excluded(path):
        raise ValueError('请选择正式训练的输出目录')
    next(path.iterdir(), None)  # verify read/search access before recording
    key = hashlib.sha256(os.fsencode(path)).hexdigest()
    target = state_dir(home)/'runs'/(key+'.json')
    old = document(target)
    run_id = str(uuid.UUID(run_id)) if run_id else old.get('runId') or str(uuid.uuid4())
    record = dict(schema=VERSION, owner=home.name, runId=run_id, path=str(path),
                  jobs=sorted(set(old.get('jobs', []) + ([str(job_id)] if job_id else []))), stamp=int(time.time()))
    atomic(target, record)
    _memory.pop(str(home), None)
    return record


def assign_identity(row, registered):
    path = Path(row['path'])
    matches = [r for r in registered if path == Path(r['path']) or Path(r['path']) in path.parents
               or row.get('originEvidence') and row['group']==r['path']]
    if matches:
        root = max(matches, key=lambda r: len(Path(r['path']).parts))
        row.update(runId=root['runId'], runOwner=root['owner'], group=root['path'], jobs=root['jobs'],attribution='registered')
    else:
        # Stable within this physical location. No merging by experiment basename.
        row['runId'] = 'path:' + hashlib.sha256(os.fsencode(row['group'])).hexdigest()
    return row


def empty_state():
    return dict(schema=VERSION, rows={}, queue=[], seen=[], denied=[], boundaries=[], roots=[],
                cycle=0, checked=0, logCursor=0, jobsStamp=0, jobSeeds=[], jobNote='', stamp=0)


def scan_chunk(state, seeds, registered=(), uid=None, seconds=3, max_dirs=1800):
    uid = os.getuid() if uid is None else uid
    queue = collections.deque(state.get('queue', []))
    seen = set(state.get('seen', []))
    queued = {item[0] for item in queue}
    rows = state.setdefault('rows', {})
    denied = set(state.get('denied', []))
    boundaries = set(state.get('boundaries', []))

    def enqueue(raw, depth=0, offset=0):
        try:
            p = Path(raw).resolve(strict=True)
        except PermissionError:
            denied.add(str(raw))
            return
        except FileNotFoundError:
            return
        except (OSError,RuntimeError):
            boundaries.add(str(raw))
            return
        if len(p.parts) < 4 or excluded(p):
            return
        value = str(p)
        if value not in seen and value not in queued:
            queue.append([value, depth, offset])
            queued.add(value)

    for seed in seeds:
        enqueue(seed)
    started = time.monotonic()
    count = 0
    while queue and count < max_dirs and time.monotonic()-started < seconds:
        raw, depth, offset = queue.popleft()
        queued.discard(raw)
        if raw in seen:
            continue
        p = Path(raw)
        count += 1
        try:
            with os.scandir(p) as entries:
                page = list(itertools.islice(entries, offset, offset+1025))
            more = len(page) > 1024
            entries = page[:1024]
            names = {e.name for e in entries}
            if offset == 0:
                hit = inspect(p, names)
                if hit and p.stat().st_uid == uid:
                    rows[raw] = assign_identity(hit, registered)
                    if STEP.fullmatch(p.name):
                        seen.add(raw)
                        # Never recurse into the weight shards of a recognized checkpoint.
                        continue
                else:
                    rows.pop(raw, None)
            consumed=0
            for entry in entries:
                if time.monotonic()-started>seconds:
                    more=True
                    break
                consumed+=1
                child = Path(entry.path)
                if child.name.startswith('.') or DENY.match(child.name) or NOT_RUN.search(child.name):
                    continue
                try:
                    if entry.is_dir():
                        if depth < 24:
                            enqueue(child, depth+1)
                        else:
                            boundaries.add(str(child))
                    elif entry.is_file():
                        config=child.name in CONFIGS or child.suffix.lower() in ('.yaml','.yml','.sh','.sbatch') or child.suffix=='.json' and re.search(r'config|args|manifest|submission',child.name,re.I)
                        if config and entry.stat().st_size<=1024*1024:
                            for hint in read_hints(child, p):
                                enqueue(hint)
                        if SINGLE.fullmatch(child.name) and entry.stat().st_uid == uid:
                            real = canonical(child)
                            hit = inspect(real) if real else None
                            if hit:
                                rows[str(real)] = assign_identity(hit, registered)
                except PermissionError:
                    denied.add(str(child))
                except OSError:
                    boundaries.add(str(child))
            if more:
                queue.append([raw, depth, offset+consumed])
                queued.add(raw)
            else:
                seen.add(raw)
        except PermissionError:
            denied.add(raw)
            seen.add(raw)
        except FileNotFoundError:
            rows.pop(raw, None)
            seen.add(raw)
        except OSError:
            boundaries.add(raw)
            seen.add(raw)
    # Deleted files disappear; permissions are explicitly unknown, not proof of deletion.
    for raw in list(rows):
        try:
            Path(raw).stat()
        except FileNotFoundError:
            del rows[raw]
        except OSError:
            denied.add(raw)
    state.update(queue=list(queue), seen=sorted(seen), denied=sorted(denied), boundaries=sorted(boundaries),
                 checked=state.get('checked', 0)+count, stamp=int(time.time()))
    return state


def snapshot(home, force=False):
    home = Path(home)
    cached = _memory.get(str(home))
    if cached and not force and time.time()-cached['stamp'] < 10:
        return cached
    folder = state_dir(home)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = folder/('index-'+os.uname().nodename+'.json')
    with _lock, (folder/'index.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return public(document(target) or empty_state())
        state = document(target, 64*1024*1024)
        if state.get('schema') != VERSION:
            state = empty_state()
        now = time.time()
        registered = registrations(home)
        state['rows']={key:assign_identity(row,registered) for key,row in state['rows'].items()}
        seeds = [r['path'] for r in registered]
        for catalog in (home/'.local/share/h800-atlas/checkpoint-scans').glob('*.json'):
            try:
                entries = json.loads(catalog.read_text())
                if isinstance(entries, list):
                    seeds.extend(p for p in entries if isinstance(p, str))
            except (OSError, ValueError):
                pass
        if not state['queue'] and (force or now-state['cycle'] > 900):
            state.update(seen=[], denied=[], boundaries=[], cycle=int(now), checked=0)
            state['roots'] = personal_roots(home)
            seeds.extend(state['roots'])
        if now-state.get('jobsStamp', 0) > 60:
            job_paths, cursor, note, remaining = job_seeds(home, state.get('logCursor', 0))
            state.update(jobSeeds=job_paths, logCursor=cursor, jobsStamp=int(now), jobNote=note,remainingJobLogs=remaining)
            refresh = {r['path'] for r in state['rows'].values()}
            refresh.update(str(Path(p).parent) for p in list(refresh))
            refresh.update(r['path'] for r in registered)
            state['seen'] = [p for p in state['seen'] if p not in refresh]
            seeds.extend(sorted(refresh))
        seeds.extend(state.get('jobSeeds', []))
        scan_chunk(state, seeds, registered)
        atomic(target, state)
        result = public(state)
        _memory[str(home)] = result
        return result


def public(state):
    items=[dict(r) for r in state.get('rows', {}).values()]
    local_names={Path(r['group']).name:r['group'] for r in items if r.get('localStore')!='NAS' and r.get('attribution')!='unconfirmed'}
    for row in items:
        if row.get('localStore')=='NAS' and not row.get('originEvidence') and row.get('attribution')!='registered':
            match=local_names.get(Path(row['group']).name)
            if match and match!=row['group']:row['attribution']='unconfirmed'
    revision=hashlib.sha256(json.dumps(sorted((r['path'],r['group'],r.get('runId'),r['updated'],r.get('attribution')) for r in items)).encode()).hexdigest()[:16]
    return dict(items=items, revision=revision, stamp=state.get('stamp', 0),
                coverage=dict(pending=len(state.get('queue', [])), pendingJobLogs=state.get('remainingJobLogs',0),checked=state.get('checked', 0),
                              unreadable=len(state.get('denied', [])), limited=len(state.get('boundaries', [])),
                              unreadablePaths=state.get('denied', [])[:10], limitedPaths=state.get('boundaries', [])[:10],
                              roots=state.get('roots', []), jobNote=state.get('jobNote', ''),
                              status='scanning' if state.get('queue') or state.get('remainingJobLogs') else 'partial' if state.get('denied') or state.get('boundaries') or state.get('jobNote') else 'bounded-complete'))


def registered_paths(home):
    """For bounded metadata reads; never grants removal rights to an arbitrary ancestor."""
    return {Path(row['path']) for row in snapshot(home)['items']}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    cmd = sub.add_parser('register', help='Register an output directory at submit/save time; repeat for resumed jobs.')
    cmd.add_argument('path')
    cmd.add_argument('--run-id', help='Existing UUID only when this is the same training run.')
    cmd.add_argument('--job-id')
    sub.add_parser('scan')
    args = parser.parse_args()
    print(json.dumps(register(Path.home(), args.path, args.run_id, args.job_id) if args.action == 'register' else snapshot(Path.home(), True), ensure_ascii=False))
