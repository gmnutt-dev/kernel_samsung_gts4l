#!/usr/bin/env python3
"""Compare a reconciled Git tree with the exact upstream release trees."""
import collections
import csv
import pathlib
import subprocess
import sys

report = pathlib.Path(sys.argv[1])
current, upstream, next_release = sys.argv[2:5]


def git(*args):
    return subprocess.check_output(['git', *args])


def entries(ref):
    result = {}
    for record in git('ls-tree', '-r', '-z', '--full-tree', ref).split(b'\0'):
        if record:
            meta, path = record.split(b'\t', 1)
            mode, kind, oid = meta.decode('ascii').split()
            assert path not in result
            result[path] = (mode, kind, oid)
    return result


def changed(a, b):
    return set(git('diff', '--no-ext-diff', '--no-renames', '--name-only', '-z', a, b, '--').split(b'\0')) - {b''}


ours, native, future = map(entries, (current, upstream, next_release))
paths = set(ours) | set(native)
delta = {p for p in set(native) | set(future) if native.get(p) != future.get(p)}
assert delta == changed(upstream, next_release)
assert {p for p in paths if ours.get(p) != native.get(p)} == changed(upstream, current)
counts = collections.Counter()
next_counts = collections.Counter()
empty = ('-', '-', '-')
with (report / 'upstream-identity.tsv').open('w', newline='', encoding='utf-8', errors='surrogateescape') as f:
    w = csv.writer(f, delimiter='\t', lineterminator='\n')
    w.writerow(['path', 'status', 'upstream_mode', 'upstream_type', 'upstream_oid', 'merged_mode', 'merged_type', 'merged_oid', 'changed_in_next_release'])
    for p in sorted(paths):
        a, b = native.get(p), ours.get(p)
        if a == b:
            status = 'identical'
        elif a is None:
            status = 'vendor_only'
        elif b is None:
            status = 'upstream_only'
        elif a[1:] == b[1:]:
            status = 'mode_only'
        else:
            status = 'different'
        counts[status] += 1
        w.writerow([p.decode('utf-8', 'surrogateescape'), status, *(a or empty), *(b or empty), int(p in delta)])
with (report / 'next-release-impact.tsv').open('w', newline='', encoding='utf-8', errors='surrogateescape') as f:
    w = csv.writer(f, delimiter='\t', lineterminator='\n')
    w.writerow(['path', 'status', 'upstream_base_mode', 'upstream_base_type', 'upstream_base_oid', 'merged_mode', 'merged_type', 'merged_oid', 'next_mode', 'next_type', 'next_oid'])
    for p in sorted(delta):
        a, b, c = native.get(p), ours.get(p), future.get(p)
        status = 'matches_next' if b == c else 'matches_base' if b == a else 'diverged'
        next_counts[status] += 1
        w.writerow([p.decode('utf-8', 'surrogateescape'), status, *(a or empty), *(b or empty), *(c or empty)])
assert sum(counts.values()) == len(paths)
assert sum(next_counts.values()) == len(delta)
summary = ''.join(f'identity_{k}={counts[k]}\n' for k in ('identical', 'mode_only', 'different', 'vendor_only', 'upstream_only'))
summary += f'identity_total_paths={len(paths)}\nnext_release_changed_paths={len(delta)}\n'
summary += ''.join(f'next_release_{k}={next_counts[k]}\n' for k in ('matches_base', 'matches_next', 'diverged'))
(report / 'upstream-identity-summary.txt').write_text(summary)
with (report / 'result.txt').open('a') as f:
    f.write(summary)
print(summary, end='')
