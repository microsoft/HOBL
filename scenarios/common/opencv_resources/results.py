# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

import csv
import hashlib
import json
import logging
import math
import re
import statistics
from pathlib import Path

from .versions import selected_versions


def defaults(params, module, windows):
    for key, value, desc in (
        ('opencv_version', 'both', 'both (4.x and 5.x), one branch, a release, or a full commit SHA'),
        ('build_config', 'aligned_workload', 'aligned_workload: shared opencv_world and examples; legacy: platform-specific recipe'),
        ('modules', 'default', 'Aligned module list: dnn,video to include with dependencies, or -dnn,-video to exclude'),
        ('cmake_defines', 'default', 'OpenCV Boolean options as distinct comma-separated NAME=ON|OFF pairs'),
        ('build_tool', 'ninja', 'ninja or ' + ('msbuild' if windows else 'make')),
        ('compiler', 'clang-cl' if windows else 'apple-clang', 'Native compiler, independent of generator'),
        ('warmup_loops', '0', 'Warm-up builds: saved individually, excluded from the summary'),
        ('loops', '1', 'Number of measured Release builds per group'),
        ('part_loops', '0', 'Additional clean diagnostic builds after scoring (pinned five-stack study only)'),
        ('keep_build_dirs', 'false', 'Keep DUT build directories after a successful archive (failures are always kept)'),
        ('summary_stat', 'median', 'Primary statistic over valid measured builds: median or mean'),
    ):
        params.setDefault(module, key, value, desc=desc)
    params.setDefault(module, 'workspace_volume', 'default', desc=(
        'default, or <DUT drive letter>-<filesystem>, e.g. D-NTFS or R-ReFS (local fixed drives only)' if windows else
        'default, or APFS to require and record one local APFS source/build volume'))
    if windows:
        params.setDefault(module, 'tuned_msbuild', 'false', desc='Use shared scheduling for aligned MSBuild Release builds')
        params.setDefault(module, 'llvm_root', 'default', desc='Windows clang-cl installation directory on the DUT (Ninja or MSBuild)')


def settings(get, windows):
    def choice(key, allowed):
        value = get(key)
        if value not in allowed:
            raise ValueError(f'{key}={value!r} is unsupported; choose from {", ".join(allowed)}.')
        return value

    def count(key, minimum):
        value = get(key)
        if not re.fullmatch('[0-9]+', value) or int(value) < minimum:
            raise ValueError(f'{key} must be an integer >= {minimum}; got {value!r}.')
        return int(value)

    volume = get('workspace_volume')
    if windows and volume != 'default':
        match = re.fullmatch(r'([A-Z])-(NTFS|ReFS)', volume, re.ASCII | re.IGNORECASE)
        if not match:
            raise ValueError(f'workspace_volume={volume!r}: specify the DUT drive letter and filesystem '
                             '(e.g. D-NTFS or R-ReFS), or use default.')
        letter, filesystem = match.groups()
        volume = letter.upper() + '-' + ('NTFS' if filesystem.upper() == 'NTFS' else 'ReFS')
    elif not windows and volume not in ('default', 'APFS'):
        raise ValueError(f'workspace_volume={volume!r}: expected default or APFS.')
    # Keep default Windows and Mac report series compatible with existing runs.
    policy = {'storage_policy': 'selected-volume-v1'} if windows and volume != 'default' else {}
    config = dict(versions=selected_versions(get('opencv_version')), workspace_volume=volume, **policy,
                  build_config=choice('build_config', ('aligned_workload', 'legacy')),
                  build_tool=choice('build_tool', ('ninja', 'msbuild') if windows else ('ninja', 'make')),
                  compiler=choice('compiler', ('clang-cl', 'msvc') if windows else ('apple-clang',)),
                  warmup_loops=count('warmup_loops', 0), loops=count('loops', 1),
                  summary_stat=choice('summary_stat', ('median', 'mean')))
    selection = get('modules')
    defines = get('cmake_defines')
    if defines != 'default':
        items = defines.split(',')
        if (not all(re.fullmatch(r'(?:ENABLE|WITH|OPENCV)_[A-Z0-9_]+=(?:ON|OFF)', item) for item in items)
                or len({item.partition('=')[0] for item in items}) != len(items)):
            raise ValueError('cmake_defines requires distinct ENABLE_*, WITH_* or OPENCV_* Boolean NAME=ON|OFF pairs.')
        config['cmake_defines'] = ','.join(sorted(items))
    if selection != 'default':
        if config['build_config'] != 'aligned_workload':
            raise ValueError('modules requires aligned_workload.')
        items = selection.split(',')
        if (not all(re.fullmatch(r'-?[a-z][a-z0-9_]*', item) for item in items)
                or len({item.startswith('-') for item in items}) != 1
                or len(set(items)) != len(items)):
            raise ValueError('modules must be distinct comma-separated names, either all included or all prefixed with "-".')
        config['modules'] = ','.join(sorted(items))
    if choice('keep_build_dirs', ('false', 'true')) == 'true':
        config['keep_build_dirs'] = True
    if windows and choice('tuned_msbuild', ('false', 'true')) == 'true':
        if (config['build_config'], config['build_tool']) != ('aligned_workload', 'msbuild'):
            raise ValueError('tuned_msbuild=true requires aligned_workload and msbuild.')
        # An omitted or false switch keeps the existing report series.
        config['tuned_msbuild'] = True
    if windows and get('llvm_root') != 'default':
        root = get('llvm_root').replace('\\', '/').rstrip('/')
        if config['compiler'] != 'clang-cl':
            raise ValueError('llvm_root requires the Windows clang-cl compiler.')
        if (not re.fullmatch(r'[A-Za-z]:/(?:[A-Za-z0-9 _().-]+/)*[A-Za-z0-9 _().-]+', root) or
                any(part.endswith(('.', ' ')) for part in root[3:].split('/'))):
            raise ValueError('llvm_root must be an absolute DUT drive path to an LLVM installation directory.')
        config['llvm_root'] = root
    parts = count('part_loops', 0)
    if parts:
        from .parts_study import PIN, STACKS
        if (config['versions'] != (PIN,) or config['build_config'] != 'aligned_workload'
                or (config['build_tool'], config['compiler']) not in STACKS):
            raise ValueError(f'part_loops requires aligned_workload, OpenCV {PIN} and a five-stack study row')
        if volume == 'default':
            raise ValueError('part_loops requires an explicit workspace_volume for the matrix')
        config['part_loops'] = parts
    return config


def hobl_version():
    # Read the same host stamp as core/hobl.py, including on packaged deployments without Git.
    try:
        with open('hobl_version.txt', encoding='utf-8-sig') as stamp:
            version = stamp.readline().strip()
    except (OSError, UnicodeError) as error:
        logging.warning('Cannot read hobl_version.txt; recording Unknown: %s', error)
        return 'Unknown'
    if not version:
        logging.warning('Empty hobl_version.txt; recording Unknown.')
        return 'Unknown'
    return version


def loop_result(output):
    markers = re.findall(r'^HOBL_OPENCV_LOOP=(.+)$', output, re.MULTILINE)
    if len(markers) != 1:
        raise ValueError('OpenCV loop returned no unique status record: ' + output[-500:])
    record = json.loads(markers[0])
    if record.get('status') not in ('passed', 'failed'):
        raise ValueError(f'Invalid OpenCV loop status: {record}')
    for key in ('seconds', 'build_user', 'build_sys', 'build_cputime'):
        if key == 'seconds' and record['status'] == 'failed' and record.get(key) is None:
            continue
        if key == 'seconds' or key in record:
            value = record.get(key)
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                raise ValueError(f'Invalid OpenCV {key}: {value!r}')
    if record['status'] == 'failed' and not record.get('reason'):
        raise ValueError('OpenCV loop failure has no reason.')
    return record


def report_series(device, config, groups):
    measured_config = {k: v for k, v in config.items() if k != 'keep_build_dirs'}
    identity = json.dumps([device, measured_config, groups], sort_keys=True).encode()
    return 'opencv-' + hashlib.sha256(identity).hexdigest()[:20]


def measure(directory, module, run_id, device, host_version, config, groups, invoke, capture=None):
    directory = Path(directory)
    raw = directory / 'opencv_raw'
    raw.mkdir(exist_ok=True)
    rows = {ref: [] for ref in groups}
    for phase, count in (('warmup', config['warmup_loops']), ('measured', config['loops'])):
        for loop in range(1, count + 1):
            for ref, group in groups.items():
                logging.info('Building OpenCV %s at %s (%s %s)', ref, group['opencv_commit'], phase, loop)
                record = dict(status='aborted', reason='No verified loop receipt; see the host hobl.log.')
                archive = raw / group['group']
                archive.mkdir(exist_ok=True)
                try:
                    record = loop_result(invoke(ref, group, phase, loop))
                finally:
                    record.update(phase=phase, loop=loop)
                    (archive / f'{phase}_{loop}.json').write_text(json.dumps({
                        **{k: v for k, v in config.items() if k != 'versions'}, **group, 'opencv_ref': ref,
                        'run_id': run_id, 'device': device, 'hobl_version': host_version, **record,
                    }, indent=2), encoding='utf-8')
                if record['status'] == 'failed':
                    logging.error('OpenCV %s %s %s: %s', ref, phase, loop, record['reason'])
                rows[ref].append(record)

    method = config['summary_stat']
    aggregate = {'median': statistics.median, 'mean': statistics.mean}[method]
    no_score = []
    summary = directory / f'{module}_results.csv'
    prefixes = {}
    with summary.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerows((('opencv_report_name', run_id.rsplit('_', 1)[0]),
                          ('opencv_report_series', report_series(device, config, groups))))
        for ref, group in groups.items():
            good = [r for r in rows[ref] if r['phase'] == 'measured' and r['status'] == 'passed']
            warm = sum(r['phase'] == 'warmup' and r['status'] == 'passed' for r in rows[ref])
            if warm != config['warmup_loops']:
                no_score.append(f"{ref}: passed {warm}/{config['warmup_loops']} requested warm-ups")
            elif not good:
                no_score.append(f'{ref}: No valid measured builds')
            times = [r['seconds'] for r in good] if warm == config['warmup_loops'] else []
            score = aggregate(times) if times else 'NA'
            metrics = {k: v for k, v in config.items() if k != 'versions'}
            metrics.update(group, opencv_ref=ref, hobl_version=host_version, device=device, run_id=run_id,
                           raw_records=f"opencv_raw/{group['group']}", valid_warmup_loops=warm, valid_loops=len(good),
                           scenario_runtime=score, min_seconds=min(times) if times else 'NA',
                           max_seconds=max(times) if times else 'NA')
            if module == 'opencv_build':
                metrics['build_time'] = score
            else:
                metrics['build_real'] = score
                for key in ('build_user', 'build_sys', 'build_cputime'):
                    metrics[key] = aggregate([r[key] for r in good]) if times else 'NA'
            if config['loops'] == 1:
                metrics['loop'] = 1
            # Keep canonical one-group fields. In a multiple-version job no two
            # groups (including two refs at the same commit) may share a metric.
            prefix = '' if len(groups) == 1 else f"{ref}_{group['group']}_{method}_"
            prefixes[ref] = prefix
            writer.writerows((prefix + key, value) for key, value in metrics.items())
    if no_score:
        raise RuntimeError('No OpenCV score: ' + '; '.join(no_score))
    if capture and config['build_config'] == 'aligned_workload':
        # All groups have finished timing and the single-run scores are already on disk.
        with summary.open('a', encoding='utf-8', newline='') as stream:
            for ref, group in groups.items():
                if all(r['status'] == 'passed' for r in rows[ref]):
                    csv.writer(stream).writerow((prefixes[ref] + 'generated_inputs_id', capture(group)))
    return all(r['status'] == 'passed' for records in rows.values() for r in records)
