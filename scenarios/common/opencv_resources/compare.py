# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

"""Check two archived OpenCV groups before comparing their build times."""

import argparse
import csv
import hashlib
import math
import re
from pathlib import Path


def read_group(path):
    run = path.parent.parent
    if path.parent.name != 'opencv_raw' or not re.fullmatch('[0-9a-f]{16}', path.name):
        raise ValueError(f'Expected an archived opencv_raw/<group> directory: {path}')
    if not (run / '.PASS').is_file():
        raise ValueError(f'No passing HOBL run marker in {run}')
    summaries = [p for name in ('opencv_build', 'mac_opencv_build')
                 if (p := run / (name + '_results.csv')).is_file()]
    if len(summaries) != 1:
        raise ValueError(f'Expected one OpenCV scenario summary in {run}')
    with summaries[0].open(encoding='utf-8-sig', newline='') as stream:
        fields = dict(csv.reader(stream))
    prefixes = [k[:-len('raw_records')] for k, v in fields.items()
                if (k == 'raw_records' or k.endswith('_raw_records')) and v == f'opencv_raw/{path.name}']
    if len(prefixes) != 1:
        raise ValueError(f'Summary does not identify exactly one group for {path}')
    prefix, = prefixes
    metrics = {k[len(prefix):]: v for k, v in fields.items() if k.startswith(prefix)}
    for key in ('opencv_commit', 'hobl_commit'):
        if not re.fullmatch('[0-9a-f]{40}', metrics[key]):
            raise ValueError(f'{path}: invalid {key}')
    if (metrics['group'] != path.name or metrics['build_config'] != 'compare'
            or metrics['summary_stat'] not in ('median', 'mean')
            or not math.isfinite(float(metrics['scenario_runtime'])) or float(metrics['scenario_runtime']) < 0
            or int(metrics['loops']) < 1 or int(metrics['warmup_loops']) < 0
            or metrics['valid_warmup_loops'] != metrics['warmup_loops'] or metrics['valid_loops'] != metrics['loops']):
        raise ValueError(f'{path}: need a complete, scored compare group; check recipe and loop counts')
    modules, targets = [(path / name).read_text(encoding='utf-8').splitlines() for name in ('modules.txt', 'targets.txt')]
    manifest = '\n'.join(modules) + '\n---\n' + '\n'.join(targets)
    if (not all(modules) or not modules or 'EXECUTABLE opencv_version' not in targets
            or hashlib.sha256(manifest.encode()).hexdigest() != metrics['workload_id']):
        raise ValueError(f'{path}: missing or inconsistent module/target inventories')
    return metrics, set(modules), set(targets)


def compare(left, right):
    a, am, at = read_group(left)
    b, bm, bt = read_group(right)
    differences = [f'{key}: {a[key]} vs {b[key]}' for key in
                   ('opencv_commit', 'hobl_commit', 'summary_stat', 'warmup_loops', 'loops') if a[key] != b[key]]
    for label, x, y in (('module', am, bm), ('target', at, bt)):
        differences.extend(f'{side} only: {label} {name}'
                           for side, extra in (('left', x - y), ('right', y - x)) for name in sorted(extra))
    return differences


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('left', type=Path)
    parser.add_argument('right', type=Path)
    args = parser.parse_args()
    try:
        differences = compare(args.left, args.right)
    except (OSError, KeyError, ValueError, csv.Error) as error:
        parser.exit(1, f'Cannot verify the comparison: {error}\n')
    if differences:
        parser.exit(1, 'Matched comparison not established:\n' + '\n'.join(differences) + '\n')
    print('Source, HOBL revision, loop protocol and module/target inventories match. '
          'Review toolchains, dependencies, storage and machine conditions before interpreting times.')
