# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

import csv
import json
import tempfile
import unittest
from pathlib import Path

from .results import defaults, loop_result, measure, settings


class Parameters(dict):
    def setDefault(self, module, key, value, desc):
        self[key] = value


def configuration(win, **overrides):
    values = Parameters()
    defaults(values, 'scenario', win)
    values.update(overrides)
    return settings(values.__getitem__, win)


def collect(directory, win, cfg, inputs):
    groups = {ref: dict(group=ref[0] * 16, opencv_commit=ref[0] * 40, workload_id='a' * 64,
                        architecture='x64' if win else 'arm64') for ref in inputs}
    module = 'opencv_build' if win else 'mac_opencv_build'

    def invoke(ref, group, phase, loop):
        seconds = inputs[ref][phase][loop - 1]
        result = dict(status='passed', seconds=seconds)
        if seconds is None:
            result.update(status='failed', reason='clean failed')
        elif not win:
            result.update(build_user=2 * seconds, build_sys=seconds, build_cputime=3 * seconds)
        return 'HOBL_OPENCV_LOOP=' + json.dumps(result)

    measure(directory, module, directory.name, 'fixture', 'f' * 40, cfg, groups, invoke)
    with (directory / f'{module}_results.csv').open(newline='') as stream:
        return dict(csv.reader(stream))


class ResultsTests(unittest.TestCase):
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
            for i in range(3):
                (root / f'cv_{i:03}').mkdir()
            first = root / 'cv_000'
            collect(first, True, configuration(True), samples)
            (first / '.PASS').touch()
            collect(root / 'cv_001', True, configuration(True), samples)
            with self.assertRaisesRegex(ValueError, 'global:module_name'):
                collect(root / 'cv_002', True, configuration(True, summary_stat='mean'), samples)
