"""Read-only reservation inventory; allocation is distinct from GPU activity."""
import re
import subprocess
import time
from datetime import datetime

_cache = None
_expires = 0


def query(*args):
    return subprocess.run(args, capture_output=True, text=True, check=True,
                          timeout=6).stdout


def fields(line):
    return dict(re.findall(r'(\w+)=([^\s]*)', line))


def value(row, key):
    text = row.get(key, '')
    return '' if text in ('(null)', 'N/A', 'None') else text


def gpu_count(tres):
    parts = dict(re.findall(r'(gres/gpu(?::[^,=]+)?)=(\d+)', tres))
    if 'gres/gpu' in parts:
        return int(parts['gres/gpu'])
    return sum(int(n) for n in parts.values())


def timestamp(text):
    try:
        return datetime.fromisoformat(text).timestamp()
    except (ValueError, OverflowError):
        return None


def assemble(reservation_text, node_text, job_text, expand, stamp):
    inventory = {}
    for line in node_text.splitlines():
        row = fields(line)
        if 'NodeName' in row:
            inventory[row['NodeName']] = dict(name=row['NodeName'], state=value(row, 'State'),
                total=gpu_count(value(row, 'CfgTRES')), allocated=gpu_count(value(row, 'AllocTRES')),
                jobs=[] if job_text is not None else None)
    for line in (job_text or '').splitlines():
        parts = line.strip().split('|')
        if len(parts) != 5:
            continue
        job, user, state, expression, reservation = parts
        for name in expand(expression):
            if name in inventory:
                inventory[name]['jobs'].append(dict(id=job, user=user, state=state,
                    reservation='' if reservation == '(null)' else reservation))
    rows = []
    for line in reservation_text.splitlines():
        row = fields(line)
        if 'ReservationName' not in row or row.get('State') not in ('ACTIVE', 'INACTIVE'):
            continue
        names = list(inventory) if value(row, 'Nodes') == 'ALL' else expand(value(row, 'Nodes'))
        rows.append(dict(name=row['ReservationName'], state=row['State'],
            start=value(row, 'StartTime'), end=value(row, 'EndTime'),
            startTs=timestamp(value(row, 'StartTime')), endTs=timestamp(value(row, 'EndTime')),
            users=value(row, 'Users').split(',') if value(row, 'Users') else [],
            accounts=value(row, 'Accounts'), groups=value(row, 'Groups'),
            partition=value(row, 'PartitionName'), flags=value(row, 'Flags'), tres=value(row, 'TRES'),
            nodes=[inventory.get(n, dict(name=n, state='UNKNOWN', total=None, allocated=None, jobs=None))
                   for n in names]))
    rows.sort(key=lambda r: (r['state'] != 'ACTIVE', r['name']))
    return dict(stamp=stamp, reservations=rows, jobsAvailable=job_text is not None)


def snapshot():
    global _cache, _expires
    if time.monotonic() < _expires and _cache is not None:
        return _cache
    try:
        text = query('scontrol', '-o', 'show', 'reservation')
        nodes = query('scontrol', '-o', 'show', 'node')
        try:
            jobs = query('squeue', '-a', '-h', '-t', 'R,CG,S,CF', '-o', '%i|%u|%T|%N|%v')
        except (OSError, subprocess.SubprocessError):
            jobs = None
        expanded = {}
        def expand(expression):
            if not expression or expression in ('(null)', 'ALL', 'N/A'):
                return []
            if expression not in expanded:
                expanded[expression] = query('scontrol', 'show', 'hostnames', expression).splitlines()
            return expanded[expression]
        _cache = assemble(text, nodes, jobs, expand, time.time())
        _expires = time.monotonic() + 25
        return _cache
    except (OSError, subprocess.SubprocessError, ValueError):
        _expires = time.monotonic() + 5
        if _cache is not None:
            _cache = dict(_cache, stale=True)
            return _cache
        return dict(error='预约信息暂时无法读取', stamp=time.time())
