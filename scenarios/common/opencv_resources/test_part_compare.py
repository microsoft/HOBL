# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from .part_compare import compare_cpu, file_cpu, load, report, summarize
from .parts_study import PIN, STACKS, collect_parts
from .results import measure
from .test_results import configuration


def save(path, data):
    payload = json.dumps(data).encode()
    path.write_bytes(payload)
    return hashlib.sha256(payload).hexdigest()


def fixture(root, stack, with_cpu=False, omit=None):
    tool, compiler = stack
    win = compiler != 'apple-clang'
    run = root / ('run-' + tool + '-' + compiler)
    run.mkdir()
    volume = 'C-NTFS' if win else 'APFS'
    cfg = configuration(win, opencv_version=PIN, build_tool=tool, compiler=compiler, workspace_volume=volume,
                        warmup_loops='1', loops='2', part_loops='2')
    src = 'C:/src' if win else '/src'
    products = ['EXECUTABLE opencv_version', 'SHARED_LIBRARY opencv_world']
    modules = ['opencv_core']
    workload = hashlib.sha256(('\n'.join(modules) + '\n---\n' + '\n'.join(products)).encode()).hexdigest()
    paths = ['modules/core/src/' + s + '.cpp' for s in ('large', 'small', 'fast', 'zero', 'missed')]
    if win:
        paths.append('modules/core/src/win.cpp')
    def tree(group):
        raw = run / 'opencv_raw' / group
        raw.mkdir(parents=True)
        build = src + '/build-' + group
        generated = build + '/modules/core/dispatch.cpp'
        model = dict(stage='configure', paths=dict(source=src, build=build), generated={generated: None},
                     targets=[dict(target=products[0], units=[], groups=[]),
                              dict(target=products[1], groups=[dict(language='CXX')],
                                   units=[dict(path=p, compileGroupIndex=0) for p in paths + [generated]])])
        (raw / 'modules.txt').write_text('\n'.join(modules) + '\n')
        (raw / 'targets.txt').write_text('\n'.join(products) + '\n')
        g = dict(group=group, opencv_commit=PIN, workload_id=workload,
                 compile_inputs_id=save(raw / 'compile-inputs.json', model), architecture='arm64',
                 parallel_jobs='8', device_hostname='PM-W' if win else 'PM-M',
                 c_compiler=compiler, cxx_compiler=compiler, cmake_executable=src + '/cmake')
        return raw, g, save(raw / 'generated-inputs.json', {generated: ('b' if win else 'c') * 64}), generated

    _, base, base_hash, _ = tree('a' * 16)
    raw, diag, diag_hash, generated = tree('b' * 16)
    def score(ref, group, phase, loop):
        seconds = 100 if phase == 'warmup' else (14 if win else 10)
        return 'HOBL_OPENCV_LOOP=' + json.dumps(dict(status='passed', seconds=seconds, build_user=0, build_sys=0,
                                                     build_cputime=0))
    measure(run, 'opencv_build' if win else 'mac_opencv_build', run.name, 'fixture', 'study-revision', cfg,
            {PIN: base}, score, lambda group: base_hash)
    def diagnostic(ref, group, phase, loop):
        assert phase == 'parts' and ref == PIN and group == diag
        durations = [15, 3, 1, 1] if win else [10, 1, 2, 0]
        actions = [dict(start=0, end=int(d * 1e6), role='compile', target='opencv_world', sources=[src + '/' + p])
                   for p, d in zip(paths, durations)]
        if win:
            actions.append(dict(start=0, end=500, role='compile', target='opencv_world', sources=[src+'/'+paths[-1]]))
        actions += [dict(start=0, end=100, role='compile', target='opencv_world', sources=[generated]),
                    dict(start=10, end=15000001, role='link', target='opencv_world', sources=[])]
        if with_cpu:
            for event in actions:
                if event['role'] == 'compile' and not (omit and event['sources'][0].endswith(omit) and loop == 2):
                    user = event['end'] // 2
                    event.update(cpu=dict(user_us=user, kernel_us=user // 2), cpu_status='measured')
        data = dict(schema=1, group=group['group'], opencv_commit=PIN, loop=loop, build_tool=tool, unit='us',
                    wall=16000000, events=actions)
        if tool == 'msbuild':
            data['file_pass'] = dict(unit='us', wall=16000000, events=actions)
            native = [{k: v for k, v in e.items() if k not in ('cpu', 'cpu_status')} for e in actions]
            data['events'] = [dict(native[0], end=8000000, sources=native[0]['sources'] + native[1]['sources']),
                              *native[2:]]
        if with_cpu:
            data.get('file_pass', data)['cpu_method'] = 'windows-job' if win else 'posix-waited-children'
        digest = save(raw / f'parts_{loop}_actions.json', data)
        return 'HOBL_OPENCV_LOOP=' + json.dumps(dict(status='passed', seconds=19, parts_sha256=digest))
    scenario = SimpleNamespace(config=cfg, groups={PIN: base}, testname=run.name, result_dir=run,
                               configure_version=lambda *args, **kwargs: 'prepared')
    with patch('scenarios.common.opencv_resources.parts_study.prepared_group', return_value=diag), \
            patch('scenarios.common.opencv_resources.parts_study.capture_generated', return_value=diag_hash):
        collect_parts(scenario, diagnostic)
    (run / '.PASS').touch()
    return run


class CompareParts(unittest.TestCase):
    def test_selected_package_must_match_both_trees(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = fixture(Path(tmp), ('ninja', 'clang-cl'))
            with (run / 'opencv_build_results.csv').open('a', encoding='utf-8', newline='') as stream:
                csv.writer(stream).writerows([('llvm_root', 'D:/fixture'), ('clang_cl_sha256', '1' * 64)])
            index = run / 'opencv_raw' / ('a' * 16) / 'parts-index.json'
            probe = json.loads(index.read_bytes())
            for value in (None, '2' * 64):
                if value:
                    probe['diagnostic']['clang_cl_sha256'] = value
                index.write_text(json.dumps(probe))
                with self.assertRaisesRegex(ValueError, 'LLVM driver differs'):
                    load(run)
            probe['diagnostic']['clang_cl_sha256'] = '1' * 64
            index.write_text(json.dumps(probe))
            self.assertEqual(load(run)['meta']['clang_cl_sha256'], '1' * 64)

    def test_cpu_pair_keeps_wall_cpu_and_missing_coverage_separate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            win = fixture(root, ('msbuild','msvc'), with_cpu=True)
            mac = fixture(root, ('ninja','apple-clang'), with_cpu=True)
            out = root/'report'
            report([win, mac], out)
            with (out/'cpu-parts.csv').open(encoding='utf-8', newline='') as stream:
                rows = list(csv.DictReader(stream))
            large = next(r for r in rows if r['part'].endswith('/large.cpp [CXX]'))
            self.assertEqual((float(large['windows_user_s']), float(large['windows_kernel_s']),
                              float(large['mac_cpu_s']), float(large['delta_cpu_s'])), (7.5, 3.75, 7.5, 3.75))
            self.assertIn('file replay: windows-job', large['windows_clock'])
            mod = next(r for r in rows if r['level'] == 'module')
            self.assertEqual(float(mod['delta_cpu_s']), 5.25)
            zero = next(r for r in rows if r['part'].endswith('/zero.cpp [CXX]'))
            self.assertEqual((float(zero['mac_cpu_s']), zero['delta_cpu_pct']), (0, ''))
            self.assertEqual(zero['status'], 'zero Mac CPU denominator')
            generated = next(r for r in rows if 'dispatch.cpp' in r['part'])
            self.assertEqual(generated['delta_cpu_s'], '')
            # A missing occurrence in just one diagnostic loop invalidates the
            # whole paired module, not other files. Old wall-only archives stay readable.
            partial = load(fixture(root, ('ninja','msvc'), with_cpu=True, omit='/small.cpp'))
            complete = load(mac)
            rows = list(compare_cpu(partial, complete))
            small = next(r for r in rows if r['part'].endswith('/small.cpp [CXX]'))
            self.assertEqual((small['windows_measured'], small['windows_cpu_s'], small['delta_cpu_s']), ('1;0', None, None))
            self.assertIsNone(next(r for r in rows if r['level'] == 'module')['delta_cpu_s'])
            legacy = load(fixture(root, ('make','apple-clang')))
            self.assertTrue(all(r['delta_cpu_s'] is None for r in compare_cpu(partial, legacy)))
            invalid = dict(role='compile', sources=['x'], target='t', cpu_status='measured',
                           cpu=dict(user_us=-1, kernel_us=0))
            with self.assertRaisesRegex(ValueError, 'Invalid compiler CPU'):
                file_cpu(dict(events=[invalid],cpu_method='windows-job'), str, {})

    def test_six_pairs_rank_different_absolute_and_relative_gaps_and_keep_exclusions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runs = [fixture(root, stack) for stack in STACKS]
            out = root / 'report'
            report(runs[::-1], out)
            def rows(name):
                with (out / name).open(encoding='utf-8', newline='') as stream:
                    return list(csv.DictReader(stream))
            all_rows = rows('all-parts.csv')
            self.assertEqual(len({(r['windows'], r['mac']) for r in all_rows}), 6)
            files = [r for r in all_rows if r['level'] == 'file work']
            def source(name):
                return next(r for r in files if r['part'].endswith('/' + name + '.cpp [CXX]'))
            for name, delta, pct in [('large', 5, 50), ('small', 2, 200), ('fast', -1, -50)]:
                row = source(name)
                self.assertEqual((float(row['delta_s']), float(row['delta_pct'])), (delta, pct))
            self.assertEqual((float(source('zero')['delta_s']), source('zero')['delta_pct']), (1, ''))
            for name in ('win', 'missed', 'dispatch'):
                self.assertEqual(source(name)['delta_s'], '')
                self.assertNotEqual(source(name)['status'], 'matched')
            for name, expected in [('by-seconds.csv', '/large.cpp'), ('by-percent.csv', '/small.cpp')]:
                first = next(r for r in rows(name) if r['level'] == 'file work')
                self.assertIn(expected, first['part'])
            mod = next(r for r in all_rows if r['level'] == 'module work (matched files)')
            self.assertEqual(float(mod['delta_s']), 7)
            wall = next(r for r in all_rows if r['level'] == 'scored wall')
            self.assertEqual(float(wall['delta_s']), 4)
            self.assertEqual(len(rows('stacks.csv')), 5)
            self.assertEqual(len({(r['stack'], r['reference']) for r in rows('within-device.csv')}), 3)
            self.assertEqual({r['diagnostic_loop'] for r in rows('timeline.csv')}, {'1', '2'})
            self.assertEqual({r['pass'] for r in rows('timeline.csv')}, {'native', 'file replay'})
            native = next(r for r in all_rows if r['windows'] == 'windows-msbuild-msvc'
                          and r['level'] == 'stage work' and r['part'] == 'compile')
            self.assertAlmostEqual(float(native['windows_s']), 10.0006)
            with self.assertRaisesRegex(ValueError, 'Duplicate'):
                report([*runs[:-1], runs[0]], root / 'bad')
            trace = runs[0] / 'opencv_raw' / ('b' * 16) / 'parts_2_actions.json'
            trace.write_bytes(trace.read_bytes() + b' ')
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                report(runs, root / 'bad')
            self.assertFalse((root / 'bad').exists())

    def test_pair_reports_matched_overlap_exclusions_and_zero_denominators(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            win, mac = fixture(root, STACKS[0]), fixture(root, STACKS[-1])
            out = root / 'pair'
            report([mac, win], out)
            with (out / 'all-parts.csv').open(newline='', encoding='utf-8') as stream:
                rows = list(csv.DictReader(stream))
            def value(level, side):
                return float(next(r[side] for r in rows if r['level'] == level))
            self.assertEqual(value('scored wall', 'windows_s'), 14)
            self.assertEqual(value('module work (matched files)', 'windows_s'), 20)
            self.assertEqual(value('module active (matched files)', 'windows_s'), 15)
            self.assertEqual(value('module active (matched files)', 'mac_s'), 10)
            with (out / 'exclusions.csv').open(newline='', encoding='utf-8') as stream:
                labels = {r['status'] for r in csv.DictReader(stream)}
            self.assertTrue({'zero Mac denominator', 'not configured on Mac', 'incomplete file coverage on Windows'} <= labels)
            self.assertFalse((out / 'within-device.csv').exists())
            with self.assertRaisesRegex(ValueError, 'one Windows and one Mac'):
                report([win, fixture(root, STACKS[1])], root / 'invalid')

    def test_overlap_partitions_wall_but_does_not_discount_work(self):
        events = [dict(role=role, start=start, end=end, target='t', sources=['x'] if role == 'compile' else [])
                  for role, start, end in [('compile', 1, 5), ('compile', 2, 6), ('link', 4, 7), ('custom', 7, 9)]]
        times, _, _ = summarize(dict(wall=10, unit='us', events=events), str, {('t', 'x'): 'x'})
        self.assertEqual(times['stage work', 'compile'], 8)
        self.assertEqual([times['wall partition', k] for k in ('compile only', 'link/archive only',
                         'compile and link/archive', 'other observed', 'no observed action')], [3, 1, 2, 2, 2])

    def test_old_scores_are_untouched_and_wrong_diagnostic_inputs_fail(self):
        self.assertNotIn('part_loops', configuration(True))
        with self.assertRaisesRegex(ValueError, 'explicit workspace_volume'):
            configuration(True, opencv_version=PIN, part_loops='1')
        for overrides in (dict(opencv_version='5.x'), dict(build_config='legacy'),
                          dict(build_tool='msbuild', compiler='clang-cl')):
            with self.subTest(overrides=overrides), self.assertRaisesRegex(ValueError, 'part_loops requires'):
                configuration(True, **dict(dict(opencv_version=PIN, part_loops='1'), **overrides))
