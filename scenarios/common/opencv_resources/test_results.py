# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import mock_open, patch

from .compare import compare
from .results import defaults, hobl_version, loop_result, measure, settings


class Parameters(dict):
    def setDefault(self, module, key, value, desc):
        self[key] = value


def configuration(win, **overrides):
    values = Parameters()
    defaults(values, 'scenario', win)
    values.update(overrides)
    return settings(values.__getitem__, win)


def release_model(win, targets):
    root = 'C:/different drive/checkout' if win else '/Volumes/fixture/source'
    return {'stage': 'configure', 'paths': {'source': root, 'build': root + '/build'}, 'generated': {},
            'targets': [{'target': target, 'groups': [{'language': 'CXX'}],
                         'units': [{'path': 'module.cpp', 'compileGroupIndex': 0}]} for target in targets]}


def collect(directory, win, cfg, inputs, inventory=None, model=None, hashes=None, host_version='host-v1'):
    groups = {ref: dict(group=ref[0] * 16, opencv_commit=ref[0] * 40, workload_id='a' * 64,
                        architecture='x64' if win else 'arm64') for ref in inputs}
    module = 'opencv_build' if win else 'mac_opencv_build'
    if inventory:
        modules, targets = inventory
        for group in groups.values():
            path = directory / 'opencv_raw' / group['group']
            path.mkdir(parents=True)
            for name, entries in (('modules', modules), ('targets', targets)):
                (path / (name + '.txt')).write_text('\n'.join(entries) + '\n', encoding='utf-8')
            identity = '\n'.join(modules) + '\n---\n' + '\n'.join(targets)
            group['workload_id'] = hashlib.sha256(identity.encode()).hexdigest()
            payload = json.dumps(model or release_model(win, targets)).encode()
            (path / 'compile-inputs.json').write_bytes(payload)
            group['compile_inputs_id'] = hashlib.sha256(payload).hexdigest()

    def invoke(ref, group, phase, loop):
        seconds = inputs[ref][phase][loop - 1]
        result = dict(status='passed', seconds=seconds)
        if seconds is None:
            result.update(status='failed', reason='clean failed')
        elif not win:
            result.update(build_user=2 * seconds, build_sys=seconds, build_cputime=3 * seconds)
        return 'HOBL_OPENCV_LOOP=' + json.dumps(result)

    def capture(group):
        payload = json.dumps(hashes or {}).encode()
        (directory / 'opencv_raw' / group['group'] / 'generated-inputs.json').write_bytes(payload)
        return hashlib.sha256(payload).hexdigest()

    measure(directory, module, directory.name, 'fixture', host_version, cfg, groups, invoke,
            capture if inventory else None)
    with (directory / f'{module}_results.csv').open(newline='') as stream:
        return dict(csv.reader(stream))


class ResultsTests(unittest.TestCase):
    def test_host_stamp_is_observed_not_supplied_by_the_plan(self):
        for win in (True, False):
            self.assertEqual(configuration(win, hobl_commit='stale-plan-value'), configuration(win))
        with patch('builtins.open', mock_open(read_data='build-7-g1234567\n')) as stamp:
            self.assertEqual(hobl_version(), 'build-7-g1234567')
            self.assertEqual(stamp.call_args.args[0], 'hobl_version.txt')
        with patch('builtins.open', mock_open(read_data='\n')), self.assertLogs(level='WARNING'):
            self.assertEqual(hobl_version(), 'Unknown')
        with patch('builtins.open', side_effect=PermissionError('unreadable stamp')), self.assertLogs(level='WARNING'):
            self.assertEqual(hobl_version(), 'Unknown')

    def test_select_independently_and_reject_bad_inputs_before_measurement(self):
        self.assertEqual(configuration(True, compiler='msvc')['build_tool'], 'ninja')
        self.assertEqual(configuration(True, build_tool='msbuild')['compiler'], 'clang-cl')
        self.assertEqual(configuration(False, build_tool='make')['compiler'], 'apple-clang')
        for overrides in (dict(loops='0'), dict(warmup_loops='-1'), dict(loops='2.5'),
                          dict(summary_stat='min'), dict(build_config='other'), dict(build_tool='make')):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                configuration(True, **overrides)
        with self.assertRaisesRegex(ValueError, 'no unique status'):
            loop_result('RPC timeout')
        with self.assertRaisesRegex(ValueError, 'Invalid OpenCV seconds'):
            loop_result('HOBL_OPENCV_LOOP={"status":"passed","seconds":-1}')
        for win, volume in ((True, 'APFS'), (True, 'E:'), (False, 'E-ReFS')):
            with self.assertRaisesRegex(ValueError, 'workspace_volume'):
                configuration(win, workspace_volume=volume)

    def test_windows_placement_requires_a_letter_for_either_filesystem(self):
        for value, expected in (('d-ntfs', 'D-NTFS'), ('D-ReFS', 'D-ReFS'),
                                ('r-rEfS', 'R-ReFS'), ('R-NTFS', 'R-NTFS')):
            with self.subTest(value=value):
                self.assertEqual(configuration(True, workspace_volume=value)['workspace_volume'], expected)
        for incomplete in ('NTFS', 'ReFS', 'R', 'R:', '-ReFS'):
            with self.subTest(value=incomplete), self.assertRaisesRegex(ValueError, 'DUT drive letter and filesystem'):
                configuration(True, workspace_volume=incomplete)

    def test_compare_archived_groups_checks_protocol_and_lists_actual_differences(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            modules, targets = ['opencv_core'], ['EXECUTABLE opencv_version', 'SHARED_LIBRARY opencv_core']

            def archive(name, win, extra=(), host_version='host-v1', **params):
                run = root / name
                run.mkdir()
                cfg = configuration(win, **params)
                collect(run, win, cfg, {ref: dict(warmup=[], measured=[5]) for ref in ('4.x', '5.x')},
                        (modules, sorted([*targets, *extra])), host_version=host_version)
                (run / '.PASS').touch()
                return run / 'opencv_raw' / ('4' * 16)

            mac = archive('mac_000', False)
            win_group = archive('w_000', True, host_version='Unknown')
            csv_path = mac.parent.parent / 'mac_opencv_build_results.csv'
            # Old archives store a full SHA under hobl_commit instead of the host version label.
            with csv_path.open(newline='') as stream:
                old_rows = list(csv.reader(stream))
            with csv_path.open('w', newline='') as stream:
                csv.writer(stream).writerows((k.replace('_hobl_version', '_hobl_commit'), 'f' * 40)
                                             if k.endswith('_hobl_version') else (k, v) for k, v in old_rows)
            with self.assertLogs(level='INFO') as logs:
                self.assertEqual(compare(win_group, mac), [])
            self.assertIn('left=Unknown, right=' + 'f' * 40, ' '.join(logs.output))
            win32 = 'EXECUTABLE opencv_version_win32'
            win = archive('win_000', True, [win32], summary_stat='mean')
            self.assertEqual(compare(win, mac), ['summary_stat: mean vs median', 'left only: target ' + win32,
                             f'left only: 1 compiled source membership(s); example: {win32}: source/module.cpp (CXX)'])
            with self.assertRaisesRegex(ValueError, 'multiple OpenCV groups; select one:.*4.x:.*5.x:'):
                compare(win.parent.parent, mac)
            (win / 'targets.txt').write_text('\n'.join(targets))
            with self.assertRaisesRegex(ValueError, 'inconsistent'):
                compare(win, mac)
            (mac.parent.parent / '.PASS').unlink()
            with self.assertRaisesRegex(ValueError, 'passing HOBL run'):
                compare(mac, win)

    def test_run_archive_uses_source_membership_generated_bytes_and_recorded_options(self):
        target = 'EXECUTABLE opencv_version'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def archive(name, win, *, digest='b' * 64, source='generated.cpp', define='CV_CPU_BASELINE=1', ref='4.x'):
                run = root / name
                run.mkdir()
                model = release_model(win, [target])
                obj = model['targets'][0]
                path = model['paths']['build'] + '/' + source
                model['generated'][path] = None
                obj['units'] += [{'path': path, 'compileGroupIndex': 0, 'isGenerated': True}]
                obj['groups'][0]['defines'] = [{'define': define}]
                collect(run, win, configuration(win, opencv_version=ref), {ref: dict(warmup=[], measured=[5])},
                        (['opencv_core'], [target]), model, {path: digest})
                (run / '.PASS').touch()
                return run

            win = archive('win_000', True)
            self.assertEqual(compare(win, archive('mac_000', False)), [])
            mismatch, = compare(win, archive('source_000', False, ref='5.x'))
            self.assertTrue(mismatch.startswith('opencv_commit: '), mismatch)
            review, = compare(win, archive('flags_000', False, define='CV_CPU_BASELINE=2'))
            self.assertIn('definitions require review', review)
            self.assertIn('CV_CPU_BASELINE=2', review)
            self.assertIn('differing post-build bytes', compare(win, archive('bytes_000', False, digest='c' * 64))[0])
            self.assertIn('without byte evidence', compare(win, archive('late_000', False, digest=None))[0])
            changed = archive('renamed_000', False, source='other.cpp')
            self.assertIn('compiled source membership', compare(win, changed)[0])
            file = next(changed.glob('opencv_raw/*/compile-inputs.json'))
            post = file.with_name('generated-inputs.json')
            original = post.read_bytes()
            post.write_bytes(original + b' ')
            with self.assertRaisesRegex(ValueError, 'generated-inputs.json: SHA-256'):
                compare(win, changed)
            post.write_bytes(original)
            file.write_bytes(file.read_bytes() + b' ')
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                compare(win, changed)
            file.unlink()
            with self.assertRaisesRegex(ValueError, 'missing compile-input evidence'):
                compare(win, changed)

    def test_snapshot_failure_occurs_after_all_timers_and_preserves_run_scores(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            groups = {r: dict(group=r[0] * 16, opencv_commit=r[0] * 40) for r in ('4.x', '5.x')}
            calls = []

            def invoke(ref, group, phase, loop):
                calls.append((ref, phase, loop))
                return 'HOBL_OPENCV_LOOP={"status":"passed","seconds":1}'

            def capture(group):
                self.assertEqual(len(calls), 6)
                raise OSError('capture unavailable')

            with self.assertRaisesRegex(OSError, 'capture unavailable'):
                measure(run, 'opencv_build', run.name, 'fixture', 'f' * 40, configuration(True, loops='2', warmup_loops='1'),
                        groups, invoke, capture)
            with (run / 'opencv_build_results.csv').open(newline='') as stream:
                metrics = dict(csv.reader(stream))
            for ref, group in groups.items():
                prefix = f"{ref}_{group['group']}_median_"
                self.assertEqual(float(metrics[prefix + 'scenario_runtime']), 1)
                self.assertNotIn(prefix + 'generated_inputs_id', metrics)

    def test_same_units_moved_into_an_object_library_are_explained_but_not_waived(self):
        with tempfile.TemporaryDirectory() as tmp:
            runs = []
            core, obj = 'SHARED_LIBRARY opencv_core', 'OBJECT_LIBRARY opencv_core_AVX2'
            for win, name in ((True, 'vs_000'), (False, 'ninja_000')):
                run = Path(tmp) / name
                run.mkdir()
                targets = ['EXECUTABLE opencv_version', core] + ([obj] if win else [])
                model = release_model(win, targets)
                unit = {'path': 'dispatch.cpp', 'compileGroupIndex': 0}
                if win:
                    model['targets'][-1]['units'] = [unit]
                else:
                    model['targets'][-1]['units'].append(unit)
                collect(run, win, configuration(win), {'4.x': dict(warmup=[], measured=[5])},
                        (['opencv_core'], targets), model)
                (run / '.PASS').touch()
                runs.append(run)
            with self.assertLogs(level='INFO') as logs:
                differences = compare(*runs)
            self.assertIn('target membership differs', ' '.join(logs.output))
            self.assertIn('left only: target ' + obj, differences)
            self.assertTrue(any('source/dispatch.cpp' in line for line in differences))

    def test_multiple_groups_warmups_and_failed_measured_rounds(self):
        for win in (True, False):
            for method in ('median', 'mean'):
                with self.subTest(win=win, method=method), tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    cfg = configuration(win, warmup_loops='1', loops='4', summary_stat=method)
                    inputs = {'4.x': dict(warmup=[90], measured=[10, 12, 20, None]),
                              '5.x': dict(warmup=[190], measured=[30, None, 40, 65])}
                    result = collect(root, win, cfg, inputs)
                    reverse = root / 'reverse'
                    reverse.mkdir()
                    reversed_result = collect(reverse, win, cfg, dict(reversed(inputs.items())))
                    for key in result:
                        if key != 'opencv_report_name' and not key.endswith('_run_id'):
                            self.assertEqual(result[key], reversed_result[key])
                    for ref, expected in zip(inputs, (12, 40) if method == 'median' else (14, 45)):
                        prefix = f'{ref}_{ref[0] * 16}_{method}_'
                        self.assertEqual(float(result[prefix + 'scenario_runtime']), expected)
                        self.assertEqual(result[prefix + 'valid_loops'], '3')
                        self.assertEqual(result[prefix + 'max_seconds'], '20' if ref == '4.x' else '65')
                        self.assertEqual(len(list((root / result[prefix + 'raw_records']).glob('*.json'))), 5)

    def test_single_value_even_median_and_no_score(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for warm, measured, expected in (([], [9], 9), ([8, 7, 6], [1, 15], 8)):
                cfg = configuration(True, loops=str(len(measured)), warmup_loops=str(len(warm)))
                result = collect(root, True, cfg, {'4.x': dict(warmup=warm, measured=measured)})
                self.assertEqual(float(result['build_time']), expected)
                self.assertEqual(float(result['min_seconds']), min(measured))
                self.assertEqual(float(result['max_seconds']), max(measured))
                if not warm:
                    self.assertEqual(result['loop'], '1')
            with self.assertRaisesRegex(RuntimeError, 'No valid measured'):
                collect(root, True, configuration(True), {'4.x': dict(warmup=[], measured=[None])})
            with (root / 'opencv_build_results.csv').open(newline='') as stream:
                metrics = dict(csv.reader(stream))
            self.assertEqual(metrics['valid_loops'], '0')
            self.assertEqual([metrics[k] for k in ('scenario_runtime', 'min_seconds', 'max_seconds')], ['NA'] * 3)
            raw = json.loads((root / metrics['raw_records'] / 'measured_1.json').read_text())
            self.assertEqual(raw['reason'], 'clean failed')

    def test_existing_study_name_cannot_average_incompatible_runs(self):
        samples = {'4.x': dict(warmup=[], measured=[15])}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i in range(4):
                (root / f'cv_{i:03}').mkdir()
            first = root / 'cv_000'
            inventory = (['opencv_core'], ['EXECUTABLE opencv_version'])
            collect(first, True, configuration(True), samples, inventory)
            (first / '.PASS').touch()
            repeat = collect(root / 'cv_001', True, configuration(True), samples, inventory, host_version='Unknown')
            self.assertEqual(repeat['hobl_version'], 'Unknown')
            receipt = root / 'cv_001' / repeat['raw_records'] / 'measured_1.json'
            self.assertEqual(json.loads(receipt.read_text())['hobl_version'], 'Unknown')
            with self.assertRaisesRegex(ValueError, 'global:module_name'):
                collect(root / 'cv_002', True, configuration(True, summary_stat='mean'), samples, inventory)
            model = release_model(True, inventory[1])
            model['targets'][0]['groups'][0]['defines'] = [{'define': 'CHANGED_INPUT=1'}]
            with self.assertRaisesRegex(ValueError, 'global:module_name'):
                collect(root / 'cv_003', True, configuration(True), samples, inventory, model)

    def test_legacy_report_series_still_checks_every_non_host_input(self):
        for refs in (('4.x',), ('4.x', '5.x')):
            with self.subTest(refs=refs), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                cfg = configuration(True, opencv_version='4.x' if len(refs) == 1 else 'both')
                samples = {ref: dict(warmup=[], measured=[5]) for ref in refs}
                old = root / 'cv_000'
                old.mkdir()
                old_sha = 'f' * 40
                groups = {r: dict(group=r[0] * 16, opencv_commit=r[0] * 40,
                                  workload_id='a' * 64, architecture='x64') for r in refs}
                old_identity = json.dumps(['fixture', old_sha, cfg, groups], sort_keys=True).encode()
                with (old / 'opencv_build_results.csv').open('w', newline='') as stream:
                    writer = csv.writer(stream)
                    writer.writerow(('opencv_report_series', 'opencv-' + hashlib.sha256(old_identity).hexdigest()[:20]))
                    for r in refs:
                        prefix = '' if len(refs) == 1 else f"{r}_{groups[r]['group']}_median_"
                        writer.writerow((prefix + 'hobl_commit', old_sha))
                (old / '.PASS').touch()
                new = root / 'cv_001'
                new.mkdir()
                collect(new, True, cfg, samples, host_version='package-label')
                with self.assertRaisesRegex(ValueError, 'global:module_name'):
                    collect(new, True, dict(cfg, compiler='msvc'), samples, host_version='package-label')

    def test_failed_warmup_keeps_receipts_but_withholds_only_its_group(self):
        for win in (True, False):
            with self.subTest(windows=win), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                cfg = configuration(win, warmup_loops='2')
                with self.assertRaisesRegex(RuntimeError, '4.x: passed 1/2 requested warm-ups'):
                    collect(root, win, cfg, {'4.x': dict(warmup=[None, 2], measured=[5]),
                                             '5.x': dict(warmup=[1, 2], measured=[7])})
                with next(root.glob('*_results.csv')).open(newline='') as stream:
                    metrics = dict(csv.reader(stream))
                prefix = '4.x_' + '4' * 16 + '_median_'
                self.assertEqual([metrics[prefix + k] for k in ('warmup_loops', 'valid_warmup_loops', 'valid_loops')],
                                 ['2', '1', '1'])
                keys = ('build_time',) if win else ('build_real', 'build_user', 'build_sys', 'build_cputime')
                for key in ('scenario_runtime', 'min_seconds', 'max_seconds', *keys):
                    self.assertEqual(metrics[prefix + key], 'NA')
                receipt = root / metrics[prefix + 'raw_records'] / 'measured_1.json'
                self.assertEqual(json.loads(receipt.read_text())['seconds'], 5)
                self.assertEqual(metrics['5.x_' + '5' * 16 + '_median_scenario_runtime'], '7')
