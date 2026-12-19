# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

"""Check two archived OpenCV groups before comparing their build times."""

import argparse
import csv
import hashlib
import logging
import math
import re
from pathlib import Path

from .compile_inputs import compare_inputs, configured_inputs, verified_json


def read_group(path):
    explicit = path.parent.name == 'opencv_raw'
    run = path.parent.parent if explicit else path
    if not (run / '.PASS').is_file():
        raise ValueError(f'No passing HOBL run marker in {run}')
    summaries = [p for name in ('opencv_build', 'mac_opencv_build')
                 if (p := run / (name + '_results.csv')).is_file()]
    if len(summaries) != 1:
        raise ValueError(f'Expected one OpenCV scenario summary in {run}')
    with summaries[0].open(encoding='utf-8-sig', newline='') as stream:
        fields = dict(csv.reader(stream))
    choices = {k[:-len('raw_records')]: v for k, v in fields.items() if k == 'raw_records' or k.endswith('_raw_records')}
    if not choices or any(not re.fullmatch('opencv_raw/[0-9a-f]{16}', v) for v in choices.values()):
        raise ValueError(f'{run}: missing or invalid OpenCV group paths')
    if not explicit and len(choices) > 1:
        rows = ', '.join(f"{fields[p + 'opencv_ref']}: {v}" for p, v in choices.items())
        raise ValueError(f'{run} has multiple OpenCV groups; select one: {rows}')
    if not explicit:
        path = run / next(iter(choices.values()))
    prefixes = [k for k, v in choices.items() if v == f'opencv_raw/{path.name}']
    if len(prefixes) != 1:
        raise ValueError(f'Summary does not identify exactly one group for {path}')
    prefix, = prefixes
    metrics = {k[len(prefix):]: v for k, v in fields.items() if k.startswith(prefix)}
    if not re.fullmatch('[0-9a-f]{40}', metrics['opencv_commit']):
        raise ValueError(f'{path}: invalid opencv_commit')
    if (metrics['group'] != path.name or metrics['build_config'] != 'aligned_workload'
            or metrics['summary_stat'] not in ('median', 'mean')
            or not math.isfinite(float(metrics['scenario_runtime'])) or float(metrics['scenario_runtime']) < 0
            or int(metrics['loops']) < 1 or int(metrics['warmup_loops']) < 0
            or metrics['valid_warmup_loops'] != metrics['warmup_loops'] or metrics['valid_loops'] != metrics['loops']):
        raise ValueError(f'{path}: need a complete, scored aligned_workload group; check recipe and loop counts')
    modules, targets = [(path / name).read_text(encoding='utf-8').splitlines() for name in ('modules.txt', 'targets.txt')]
    manifest = '\n'.join(modules) + '\n---\n' + '\n'.join(targets)
    if (not all(modules) or not modules or 'EXECUTABLE opencv_version' not in targets
            or hashlib.sha256(manifest.encode()).hexdigest() != metrics['workload_id']):
        raise ValueError(f'{path}: missing or inconsistent module/target inventories')
    file = path / 'compile-inputs.json'
    model = verified_json(file, metrics.get('compile_inputs_id'))
    hashes = verified_json(path / 'generated-inputs.json', metrics.get('generated_inputs_id'))
    return metrics, set(modules), set(targets), configured_inputs(model, hashes, set(targets), file)


def compare(left, right):
    a, am, at, ai = read_group(left)
    b, bm, bt, bi = read_group(right)
    logging.info('HOBL host versions (informational): left=%s, right=%s',
                 a.get('hobl_version') or 'Unknown', b.get('hobl_version') or 'Unknown')
    differences = [f'{key}: {a[key]} vs {b[key]}' for key in
                   ('opencv_commit', 'summary_stat', 'warmup_loops', 'loops') if a[key] != b[key]]
    if a.get('cmake_defines') != b.get('cmake_defines'):
        differences.append(f'cmake_defines: {a.get("cmake_defines", "default")} vs {b.get("cmake_defines", "default")}')
    for label, x, y in (('module', am, bm), ('target', at, bt)):
        differences.extend(f'{side} only: {label} {name}'
                           for side, extra in (('left', x - y), ('right', y - x)) for name in sorted(extra))
    return differences + compare_inputs(ai, bi)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('left', type=Path)
    parser.add_argument('right', type=Path)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    try:
        differences = compare(args.left, args.right)
    except (OSError, KeyError, TypeError, ValueError, csv.Error) as error:
        parser.exit(1, f'Cannot verify the comparison: {error}\n')
    if differences:
        parser.exit(1, 'Matched comparison not established:\n' + '\n'.join(differences) + '\n')
    print('OpenCV source, loop protocol, configured product/source inventories and available generated '
          'input snapshots match. Review compiler settings, dependencies, storage and machine conditions before '
          'interpreting times; these archives do not trace compiler executions.')
