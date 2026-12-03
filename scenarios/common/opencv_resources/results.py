# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

import csv
import hashlib
import json
import logging
import math
import re
import statistics
import subprocess
from pathlib import Path

from .versions import selected_versions


def defaults(params, module, windows):
    for key, value, desc in (
        ('opencv_version', 'both', 'both (4.x and 5.x), one branch, a release, or a full commit SHA'),
        ('build_config', 'compare', 'Shared comparison recipe or platform-specific legacy recipe'),
        ('build_tool', 'ninja', 'ninja or ' + ('msbuild' if windows else 'make')),
        ('compiler', 'clang-cl' if windows else 'apple-clang', 'Native compiler, independent of generator'),
        ('warmup_loops', '0', 'Warm-up builds: saved individually, excluded from the summary'),
        ('loops', '1', 'Number of measured Release builds per group'),
        ('summary_stat', 'median', 'Primary statistic over valid measured builds: median or mean'),
        ('hobl_commit', '', 'Full HOBL revision for a deployed host without a Git checkout'),
    ):
        params.setDefault(module, key, value, desc=desc)
    params.setDefault(module, 'workspace_volume', 'default', desc=(
        'default, or <DUT drive letter>-<filesystem>, e.g. D-NTFS or R-ReFS (local fixed drives only)' if windows else
        'default, or APFS to require and record one local APFS source/build volume'))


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
    return dict(versions=selected_versions(get('opencv_version')), workspace_volume=volume,
                build_config=choice('build_config', ('compare', 'legacy')),
                build_tool=choice('build_tool', ('ninja', 'msbuild') if windows else ('ninja', 'make')),
                compiler=choice('compiler', ('clang-cl', 'msvc') if windows else ('apple-clang',)),
                warmup_loops=count('warmup_loops', 0), loops=count('loops', 1),
                summary_stat=choice('summary_stat', ('median', 'mean')))


def _read_checkout_head(git_dir):
    """Read ordinary files-format checkout metadata without running Git as the job account."""
    head = (git_dir / 'HEAD').read_bytes().strip()
    if re.fullmatch(rb'[0-9a-f]{40}', head):
        return head.decode('ascii')
    prefix = b'ref: '
    ref = head[len(prefix):]
    if (not head.startswith(prefix) or not re.fullmatch(rb'refs/heads/[A-Za-z0-9_./-]+', ref)
            or any(part in (b'', b'.', b'..') for part in ref.split(b'/'))):
        raise ValueError('Unsupported HOBL HEAD reference.')
    try:
        oid = (git_dir / ref.decode('ascii')).read_bytes().strip()
    except FileNotFoundError:
        with (git_dir / 'packed-refs').open('rb') as refs:
            oid = next((sha for sha, sep, name in (line.rstrip(b'\r\n').partition(b' ') for line in refs)
                        if sep and name == ref), b'')
    if not re.fullmatch(rb'[0-9a-f]{40}', oid):
        raise ValueError('Cannot resolve HOBL HEAD to a full commit SHA.')
    return oid.decode('ascii')


def hobl_commit(override):
    if override and not re.fullmatch('[0-9a-f]{40}', override):
        raise ValueError('hobl_commit must be a full lowercase Git SHA.')
    root = Path(__file__).resolve().parents[3]
    git_dir = root / '.git'
    if git_dir.exists():
        try:
            actual = subprocess.check_output(['git', '-C', str(root), 'rev-parse', '--verify', 'HEAD'],
                                             text=True, stderr=subprocess.PIPE, errors='replace').strip()
        except (subprocess.CalledProcessError, FileNotFoundError) as error:
            detail = (getattr(error, 'stderr', '') or str(error)).strip()
            if not git_dir.is_dir() or (git_dir / 'commondir').exists() or (git_dir / 'reftable').exists():
                raise ValueError(f'Cannot read the HOBL revision from {root}: {detail}') from error
            try:
                actual = _read_checkout_head(git_dir)
            except (OSError, ValueError) as metadata_error:
                raise ValueError(f'Cannot read the HOBL revision from {root}: '
                                 f'{detail}; {metadata_error}') from metadata_error
            logging.warning('Git could not resolve HOBL HEAD (%s); read %s from checkout metadata.', detail, actual)
        if override and actual != override:
            raise ValueError(f'hobl_commit={override} does not match the host checkout {actual}.')
        return actual
    if not override:
        raise ValueError('Set the scenario hobl_commit to the deployed HOBL revision on a packaged host.')
    return override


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


def report_series(directory, module, run_id, device, revision, config, groups):
    # HOBL allocates the run directory before scenario setup. Its name, not a
    # metric inside our CSV, determines which columns Excel averages together.
    name = run_id.rsplit('_', 1)[0]
    identity = json.dumps([device, revision, config, groups], sort_keys=True).encode()
    series = 'opencv-' + hashlib.sha256(identity).hexdigest()[:20]
    for sibling in directory.parent.iterdir():
        if (sibling == directory or not re.fullmatch(re.escape(name) + '_[0-9]{3}', sibling.name)
                or not (sibling / '.PASS').exists()):
            continue
        previous = sibling / f'{module}_results.csv'
        if previous.is_file():
            with previous.open(encoding='utf-8-sig', newline='') as stream:
                if dict(csv.reader(stream)).get('opencv_report_series') == series:
                    continue
        raise ValueError(f'{sibling.name} used this report name for another or unknown configuration. '
                         f'Set a distinct global:module_name (for example cv_{series[-10:]}).')
    return name, series


def measure(directory, module, run_id, device, revision, config, groups, invoke, capture=None):
    directory = Path(directory)
    name, series = report_series(directory, module, run_id, device, revision, config, groups)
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
                        'run_id': run_id, 'device': device, 'hobl_commit': revision, **record,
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
        writer.writerows((('opencv_report_name', name), ('opencv_report_series', series)))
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
            metrics.update(group, opencv_ref=ref, hobl_commit=revision, device=device, run_id=run_id,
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
    if capture and config['build_config'] == 'compare':
        # All groups have finished timing and the single-run scores are already on disk.
        with summary.open('a', encoding='utf-8', newline='') as stream:
            for ref, group in groups.items():
                if all(r['status'] == 'passed' for r in rows[ref]):
                    csv.writer(stream).writerow((prefixes[ref] + 'generated_inputs_id', capture(group)))
