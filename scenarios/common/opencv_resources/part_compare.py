# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

"""Compare elapsed and compiler CPU times for one Windows/Mac pair or all five stacks."""

import argparse
import csv
import json
import re
import statistics
from collections import Counter, defaultdict
from itertools import chain
from pathlib import Path

from .compare import read_group
from .compile_inputs import by_source, configured_inputs, source_location, verified_json
from .parts_study import PIN, STACKS


BUCKETS = ('compile only', 'link/archive only', 'compile and link/archive', 'other observed', 'no observed action')


def module(path):
    root, _, relative = path.partition('/')
    bits = relative.split('/')
    if root == 'external':
        return 'external'
    if bits[0] in ('modules', '3rdparty', 'samples', 'apps') and len(bits) >= 3:
        return '/'.join(bits[:2])
    return bits[0] if len(bits) > 1 else 'top level'


def bucket(active):
    compile, link = active['compile'], active['archive'] + active['link']
    if compile and link:
        return BUCKETS[2]
    if compile or link:
        return BUCKETS[0 if compile else 1]
    return BUCKETS[3 if active['custom'] else 4]


def summarize(data, locate, units, file_intervals=None):
    wall = data['wall']
    if type(wall) is not int or wall <= 0 or data['unit'] != 'us':
        raise ValueError('Invalid diagnostic clock, expected positive microseconds')
    times, counts, edges, timeline = Counter(), Counter(), [], []
    for event in data['events']:
        start, end, role, target = (event[k] for k in ('start', 'end', 'role', 'target'))
        if (type(start) is not int or type(end) is not int or not 0 <= start <= end <= wall or
                role not in ('compile', 'archive', 'link', 'custom') or not isinstance(event['sources'], list)):
            raise ValueError(f'Invalid action interval or role: {event}')
        sources = [locate(s) for s in event['sources']]
        keys = [('stage work', role)]
        if role in ('link', 'archive'):
            keys.append(('product work', role + ': ' + target))
        if role == 'compile':
            keys.append(('target compile work', target))
            label = units.get((target, sources[0])) if len(sources) == 1 else None
            if label is not None:
                keys.extend([('file work', label), ('module work (all observed)', module(sources[0]))])
                if file_intervals is not None:
                    file_intervals[label].append((start, end))
            else:
                keys.append(('unassigned compile work', target))
        for key in keys:
            times[key] += end - start
            counts[key] += 1
        edges.extend(((start, role, 1), (end, role, -1)))
        timeline.append((start / 1e6, end / 1e6, role, target, json.dumps(sources, ensure_ascii=False)))
    if not counts['stage work', 'compile'] or not counts['stage work', 'link']:
        raise ValueError('Diagnostic loop has no compile or link coverage')
    active, cursor = Counter(), 0
    for label in BUCKETS:
        times['wall partition', label] = 0
    for stamp, role, delta in sorted(edges):
        times['wall partition', bucket(active)] += stamp - cursor
        active[role] += delta
        cursor = stamp
    times['wall partition', bucket(active)] += wall - cursor
    times['diagnostic wall', 'clean Release build'] = wall
    return times, counts, timeline


def file_cpu(trace, locate, units):
    """CPU microseconds and measured invocation counts, never filled from elapsed time."""
    sample = defaultdict(Counter)
    for event in trace['events']:
        cpu = event.get('cpu')
        if cpu is None:
            if event.get('cpu_status') == 'measured':
                raise ValueError('Measured compile CPU is missing its counters')
            continue
        if (trace.get('cpu_method') not in ('windows-job', 'posix-waited-children') or
                event.get('cpu_status') != 'measured' or event['role'] != 'compile' or
                not isinstance(cpu, dict) or any(type(cpu.get(k)) is not int or cpu[k] < 0
                                                  for k in ('user_us', 'kernel_us'))):
            raise ValueError('Invalid compiler CPU measurement')
        if len(event['sources']) == 1:
            label = units.get((event['target'], locate(event['sources'][0])))
            if label is not None:
                sample[label].update(user=cpu['user_us'], kernel=cpu['kernel_us'], measured=1)
    return sample


def load(path):
    meta, _, targets, (base_options, base_generated) = read_group(path)
    if meta['opencv_commit'] != PIN or int(meta.get('part_loops', 0)) <= 0:
        raise ValueError(f'{path}: expected {PIN} and part_loops > 0; old scores contain no action timings')
    group = path if path.parent.name == 'opencv_raw' else path / meta['raw_records']
    index = json.loads((group / 'parts-index.json').read_bytes())
    diag = index['diagnostic']
    identities = ('opencv_commit', 'workload_id', 'parallel_jobs', 'architecture', 'c_compiler', 'cxx_compiler',
                  'device_hostname', 'cmake_executable')
    if (index['schema'] != 1 or index['base_group'] != group.name or index['run_id'] != meta['run_id']
            or not re.fullmatch('[a-f0-9]{16}', diag['group']) or diag['group'] == group.name
            or any(str(diag[k]) != meta[k] for k in identities) or len(index['loops']) != int(meta['part_loops'])):
        raise ValueError(f'{path}: mismatched diagnostic run, group, workload or loop count')
    if 'llvm_root' in meta and (not re.fullmatch('[0-9a-f]{64}', meta.get('clang_cl_sha256', ''))
                               or diag.get('clang_cl_sha256') != meta['clang_cl_sha256']):
        raise ValueError(f'{path}: selected LLVM driver differs between scored and diagnostic trees')
    raw = group.parent / diag['group']
    model = verified_json(raw / 'compile-inputs.json', diag['compile_inputs_id'])
    snapshots = verified_json(raw / 'generated-inputs.json', index['generated_inputs_id'])
    options, generated = configured_inputs(model, snapshots, targets, raw)
    def multiplicities(items):
        return {key: sum(v.values()) for key, v in items.items()}
    if multiplicities(base_options) != multiplicities(options):
        raise ValueError(f'{path}: diagnostic and scored trees do not configure the same source membership')
    labels = {(p, lang): f'{p} [{lang}]' for p, lang in by_source(options)}
    units, expected, modules, generated_labels = {}, Counter(), {}, {}
    for (product, p, lang), contexts in options.items():
        key = (product.split(' ', 1)[1], p)
        label = labels[p, lang]
        units[key] = label if key not in units or units[key] == label else None
        expected[label] += sum(contexts.values())
        modules[label] = module(p)
        if p in generated:
            generated_labels[label] = generated[p] if generated[p] == base_generated.get(p) else None
    rounds, file_intervals, cpu_rounds, cpu_clocks = [], [], [], []
    for loop, digest in enumerate(index['loops'], 1):
        data = verified_json(raw / f'parts_{loop}_actions.json', digest)
        if (data['schema'], data['group'], data['opencv_commit'], data['loop'], data['build_tool']) != (
                1, diag['group'], PIN, loop, meta['build_tool']):
            raise ValueError(f'{raw}: action data belong to a different configuration or loop')
        locate = source_location(model['paths'])
        intervals = defaultdict(list)
        times, counts, timeline = summarize(data, locate, units, intervals)
        timeline = [('native', *event) for event in timeline]
        if 'file_pass' in data:
            if meta['build_tool'] != 'msbuild':
                raise ValueError(f'{raw}: unexpected separate file pass')
            intervals.clear()
            replay, rc, rt = summarize(data['file_pass'], locate, units, intervals)
            levels = {'file work', 'module work (all observed)', 'unassigned compile work'}
            for dest, src in ((times, replay), (counts, rc)):
                for key in list(dest):
                    if key[0] in levels:
                        del dest[key]
                dest.update({k: v for k, v in src.items() if k[0] in levels})
            timeline.extend(('file replay', *event) for event in rt)
        rounds.append((times, counts, timeline))
        file_intervals.append(intervals)
        trace = data.get('file_pass', data)
        expected_method = 'posix-waited-children' if meta['compiler'] == 'apple-clang' else 'windows-job'
        if trace.get('cpu_method') not in (None, expected_method):
            raise ValueError(f'{raw}: CPU method does not match the recorded compiler platform')
        if meta['build_tool'] == 'msbuild' and (data.get('cpu_method') or any(
                e.get('cpu') is not None or e.get('cpu_status') == 'measured' for e in data['events'])):
            raise ValueError(f'{raw}: per-file MSBuild CPU must come from the separate replay')
        cpu_rounds.append(file_cpu(trace, locate, units))
        cpu_clocks.append(('file replay' if 'file_pass' in data else 'native') + ': ' +
                          trace.get('cpu_method', 'not recorded'))
    return dict(meta=meta, expected=expected, generated=generated_labels, modules=modules, rounds=rounds,
                file_intervals=file_intervals, cpu_rounds=cpu_rounds, cpu_clocks=cpu_clocks)


def matched_file(name, win, mac, labels):
    for label, side in zip(labels, (win, mac)):
        if name not in side['expected']:
            return f'not configured on {label}'
        if any(c['file work', name] != side['expected'][name] for _, c, _ in side['rounds']):
            return f'incomplete file coverage on {label}'
    if win['expected'][name] != mac['expected'][name]:
        return 'different compile counts'
    if name.startswith('external/'):
        return 'external input identity unverified'
    if name in win['generated'] or name in mac['generated']:
        a, b = win['generated'].get(name), mac['generated'].get(name)
        if not a or a != b:
            return 'generated content differs or is unverified'
    return 'matched'


def stack_name(stack):
    return ('mac-' if stack[1] == 'apple-clang' else 'windows-') + '-'.join(stack)


def active_time(intervals):
    total = end = 0
    for start, stop in sorted(intervals):
        total += max(0, stop - max(start, end))
        end = max(end, stop)
    return total


def compare_pair(win, mac, labels=('Windows', 'Mac')):
    method = {'mean': statistics.mean, 'median': statistics.median}[win['meta']['summary_stat']]
    files = win['expected'].keys() | mac['expected'].keys()
    status = {name: matched_file(name, win, mac, labels) for name in files}
    def values(side):
        loops, quantities = [], []
        for (times, counts, _), intervals in zip(side['rounds'], side['file_intervals']):
            t = times.copy()
            n = counts.copy()
            by_module = defaultdict(list)
            for name in files:
                if status[name] == 'matched':
                    key = 'module work (matched files)', side['modules'][name]
                    t[key] += t['file work', name]
                    n[key] += n['file work', name]
                    by_module[key[1]].extend(intervals[name])
            for name, spans in by_module.items():
                t['module active (matched files)', name] = active_time(spans)
                n['module active (matched files)', name] = len(spans)
            loops.append(t)
            quantities.append(n)
        keys = set().union(*(t.keys() for t in loops))
        combined = {k: method([t[k] for t in loops]) / 1e6 if all(k in t for t in loops) else None for k in keys}
        combined['scored wall', 'clean Release build'] = float(side['meta']['scenario_runtime'])
        return combined, {k: ';'.join(str(n.get(k, 0)) for n in quantities)
                          for k in set().union(*(n.keys() for n in quantities))}
    (left, left_n), (right, right_n) = values(win), values(mac)
    rows = []
    for level, name in sorted(left.keys() | right.keys() | {('file work', name) for name in files}):
        key = level, name
        a, b = left.get(key), right.get(key)
        reason = status[name] if level == 'file work' else 'observed'
        if level == 'unassigned compile work':
            reason = 'batch or unmapped; not distributed'
        if reason in ('observed', 'matched') and (a is None or b is None):
            reason = 'not observed in every loop on ' + (labels[0] if a is None else labels[1])
        comparable = reason in ('matched', 'observed')
        delta = a - b if comparable else None
        percent = 100 * delta / b if comparable and b else None
        rows.append(dict(level=level, part=name, windows_s=a, mac_s=b, delta_s=delta, delta_pct=percent,
                         windows_actions=left_n.get(key), mac_actions=right_n.get(key),
                         windows_configured=win['expected'].get(name) if level == 'file work' else None,
                         mac_configured=mac['expected'].get(name) if level == 'file work' else None,
                         status=f'zero {labels[1]} denominator' if comparable and b == 0 else reason))
    return rows


def write_csv(file, fields, rows):
    with file.open('x', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def compare_cpu(win, mac):
    labels = ('Windows', 'Mac')
    names = win['expected'].keys() | mac['expected'].keys()
    matches = {n: matched_file(n, win, mac, labels) for n in names}
    modules = defaultdict(list)
    for n in sorted(names):
        if matches[n] == 'matched':
            modules[win['modules'][n]].append(n)

    def values(side, members):
        expected = sum(side['expected'].get(n, 0) for n in members)
        method = {'mean': statistics.mean, 'median': statistics.median}[side['meta']['summary_stat']]
        loops = [sum((r[n] for n in members if n in r), Counter()) for r in side['cpu_rounds']]
        count = ';'.join(str(c['measured']) for c in loops)
        complete = all(r.get(n, {}).get('measured', 0) == side['expected'][n] for r in side['cpu_rounds']
                       for n in members if n in side['expected'])
        if not expected or not complete:
            return (None, None, None, count, expected)
        # Aggregate a loop before summarizing. Median(user)+median(kernel)
        # need not equal median(user+kernel) across several distinct loops.
        usec = ([c['user'] for c in loops], [c['kernel'] for c in loops],
                [c['user'] + c['kernel'] for c in loops])
        return (*[method(v) / 1e6 for v in usec], count, expected)

    def row(level, part, members, status):
        a, b = (values(side, members) for side in (win, mac))
        if status == 'matched' and (a[2] is None or b[2] is None):
            missing = ' and '.join(label for label, v in zip(labels, (a, b)) if v[2] is None)
            status = 'missing or incomplete CPU coverage on ' + missing
        delta = a[2] - b[2] if status == 'matched' else None
        return dict(level=level, part=part, matched_sources=len(members) if level == 'module' else None,
                    windows_user_s=a[0], windows_kernel_s=a[1], windows_cpu_s=a[2],
                    mac_user_s=b[0], mac_kernel_s=b[1], mac_cpu_s=b[2], delta_cpu_s=delta,
                    delta_cpu_pct=100 * delta / b[2] if delta is not None and b[2] else None,
                    windows_measured=a[3], windows_expected_per_loop=a[4],
                    mac_measured=b[3], mac_expected_per_loop=b[4],
                    status='zero Mac CPU denominator' if delta is not None and b[2] == 0 else status)
    for n in sorted(names):
        yield row('file', n, [n], matches[n])
    for mod, members in sorted(modules.items()):
        yield row('module', mod, members, 'matched')


def write_cpu_report(output, pairs):
    rows = (dict(windows=stack_name((w['meta']['build_tool'], w['meta']['compiler'])),
                 mac=stack_name((m['meta']['build_tool'], m['meta']['compiler'])),
                 windows_run=w['meta']['run_id'], mac_run=m['meta']['run_id'],
                 windows_clock=';'.join(w['cpu_clocks']), mac_clock=';'.join(m['cpu_clocks']), **r)
            for w, m in pairs for r in compare_cpu(w, m))
    first = next(rows)
    write_csv(output / 'cpu-parts.csv', first.keys(), chain([first], rows))


def report(paths, output):
    stacks = {}
    for path in paths:
        side = load(path)
        meta = side['meta']
        stack = meta['build_tool'], meta['compiler']
        if stack not in STACKS or stack in stacks:
            raise ValueError(f'Duplicate or unexpected stack: {stack}')
        stacks[stack] = side
    windows = [s for s in STACKS[:3] if s in stacks]
    macs = [s for s in STACKS[3:] if s in stacks]
    if len({s['meta'].get('cmake_defines') for s in stacks.values()}) != 1:
        raise ValueError('cmake_defines differs between diagnostic stacks')
    if not (len(windows) == len(macs) == 1 or len(stacks) == len(STACKS)):
        raise ValueError('Provide one Windows and one Mac archive, or the complete five-stack matrix')
    for k in ('summary_stat', 'warmup_loops', 'loops', 'part_loops', 'architecture', 'hobl_version'):
        values = {s['meta'][k] for s in stacks.values()}
        if k == 'architecture':
            values = {'x86_64' if v == 'x64' else v for v in values}
        if len(values) != 1 or (k == 'hobl_version' and ('Unknown' in values or '' in values)):
            raise ValueError(f'Matrix differs in {k}; use one protocol and host revision')
    for pair in (STACKS[:2], STACKS[3:]):
        if all(s in stacks for s in pair) and any(
                len({stacks[s]['meta'][k] for s in pair}) != 1 for k in ('c_compiler', 'cxx_compiler')):
            raise ValueError(f'{pair}: keep the compiler version fixed when comparing generators')
    for group in (windows, macs):
        for k in ('device_hostname', 'workspace_volume', 'parallel_jobs'):
            vals = {stacks[s]['meta'][k] for s in group}
            if len(vals) != 1 or (k == 'workspace_volume' and 'default' in vals):
                raise ValueError(f'{group}: inconsistent or unverified {k}: {vals}')
    rows = [dict(windows=stack_name(w), mac=stack_name(m), **row)
            for w in windows for m in macs for row in compare_pair(stacks[w], stacks[m])]
    output.mkdir(parents=True, exist_ok=False)
    fields = rows[0].keys()
    write_csv(output / 'all-parts.csv', fields, rows)
    write_csv(output / 'exclusions.csv', fields, (r for r in rows if r['status'] not in ('matched', 'observed')))
    write_cpu_report(output, ((stacks[w], stacks[m]) for w in windows for m in macs))
    for key, file in (('delta_s', 'by-seconds.csv'), ('delta_pct', 'by-percent.csv')):
        positive = (r for r in rows if r[key] is not None and r[key] > 0)
        write_csv(output / file, fields, sorted(positive, key=lambda r: (r['windows'], r['mac'], r['level'],
                                                                          -r[key], r['part'])))
    controls = []
    for a, b in ((STACKS[0], STACKS[1]), (STACKS[1], STACKS[2]), (STACKS[3], STACKS[4])):
        if a not in stacks or b not in stacks:
            continue
        labels = stack_name(a), stack_name(b)
        for r in compare_pair(stacks[a], stacks[b], labels):
            controls.append(dict(stack=labels[0], reference=labels[1], level=r['level'], part=r['part'],
                                 stack_s=r['windows_s'], reference_s=r['mac_s'], delta_s=r['delta_s'],
                                 delta_pct=r['delta_pct'], status=r['status']))
    if controls:
        write_csv(output / 'within-device.csv', controls[0].keys(), controls)
    identity = ('run_id', 'group', 'opencv_commit', 'build_config', 'hobl_version', 'device_hostname',
                'architecture', 'workspace_volume', 'c_compiler', 'cxx_compiler', 'parallel_jobs',
                'warmup_loops', 'loops', 'part_loops', 'summary_stat')
    write_csv(output / 'stacks.csv', ('stack', 'tuned_msbuild', *identity), (
        dict(stack=stack_name(s), tuned_msbuild=stacks[s]['meta'].get('tuned_msbuild', 'not requested'),
             **{k: stacks[s]['meta'][k] for k in identity}) for s in windows + macs))
    with (output / 'timeline.csv').open('x', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(('stack', 'diagnostic_loop', 'pass', 'start_s', 'end_s', 'role', 'target', 'sources'))
        for stack in windows + macs:
            for n, (_, _, timeline) in enumerate(stacks[stack]['rounds'], 1):
                writer.writerows((stack_name(stack), n, *event) for event in timeline)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='new report directory in approved local storage')
    parser.add_argument('groups', type=Path, nargs='+', help='one Windows/Mac pair or all five passing stacks')
    args = parser.parse_args()
    try:
        report(args.groups, args.output)
    except (OSError, KeyError, TypeError, ValueError, csv.Error) as error:
        parser.exit(1, f'Cannot compare build parts: {error}\n')
