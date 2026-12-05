# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

import csv
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from openpyxl import load_workbook
from utilities.open_source import gen_study_report, gen_study_report_json, rollup_metrics, rollup_metrics_json

from .test_results import collect, configuration


class StudyReportingTests(unittest.TestCase):
    def test_same_name_collisions_are_handled_only_in_study_reports(self):
        def report(module, *args):
            output = io.StringIO()
            with patch.object(sys, 'argv', [module.__name__, *map(str, args)]), redirect_stdout(output):
                try:
                    module.main()
                except SystemExit as exit_status:
                    self.assertEqual(exit_status.code, 0, output.getvalue())
            return output.getvalue()

        with tempfile.TemporaryDirectory() as tmp:
            study = Path(tmp)
            docs = Path(__file__).resolve().parents[3] / 'docs'
            weights = study / 'weights.json'
            template = json.loads((docs / 'hobl_study_report_weighting.json').read_text())
            for name in ('cv', 'unmarked', 'broken', 'ordinary', 'retry'):
                template['score card headers'][name] = name
            weights.write_text(json.dumps(template))

            def add(name, index, seconds, compiler=None, passed=True, corrupt=False):
                run = study / 'Power' / f'{name}_{index:03}'
                run.mkdir(parents=True)
                if compiler is not None:
                    collect(run, True, configuration(True, opencv_version='4.x', compiler=compiler),
                            {'4.x': dict(warmup=[], measured=[seconds])})
                    if corrupt:
                        file = run / 'opencv_build_results.csv'
                        with file.open(newline='') as f:
                            rows = list(csv.reader(f))
                        with file.open('w', newline='') as f:
                            csv.writer(f).writerows((k, '' if k == 'opencv_report_series' else v) for k, v in rows)
                else:
                    (run / 'ordinary_results.csv').write_text(f'scenario_runtime,{seconds}\n')
                (run / 'run_info.csv').write_text(f'Run Type,Power\nTest Name,{name}\nRun Number,{index:03}\n')
                (run / 'fixture_power_data.csv').write_text(f'Total Power (W),{seconds}\n')
                (run / 'hobl.log').touch()
                (run / ('.PASS' if passed else '.FAIL')).touch()

            def generate():
                report(rollup_metrics, '-r', '-d', study)
                report(rollup_metrics_json, '-r', '-d', study)
                # The optional Excel-to-HTML conversion is not part of this test.
                with patch.object(gen_study_report.xw, 'App', side_effect=OSError('no Excel desktop')):
                    report(gen_study_report, '-template', docs / 'basic_study_report_template.xlsx',
                           '-name', 'fixture.xlsx', study)
                json_log = report(gen_study_report_json, '-template', weights, '-name', 'study.json',
                                  '-dashboard_url', 'https://example.invalid/', study)
                self.assertTrue((study / 'study.json').is_file(), json_log)
                return json.loads((study / 'study.json').read_text()), json_log

            for i, value in enumerate((2, 6)):
                add('cv', i, value, 'msvc')
                add('ordinary', i, value)
                add('unmarked', i, value, 'msvc' if i == 0 else None)
                add('broken', i, value, 'msvc', corrupt=True)
            add('retry', 0, 7, 'msvc')
            add('retry', 1, 200, 'clang-cl', passed=False)
            add('cv', 2, 40, 'clang-cl')
            data, log = generate()
            self.assertIn('cv has different or unidentified', log)
            self.assertEqual(sorted(r['Metrics']['scenario_runtime'] for r in data['Runs'] if r['Test Name'] == 'cv'),
                             [2, 6, 40])
            self.assertEqual(sum(r['Test Name'] == 'retry' for r in data['Runs']), 1)
            scorecard = {r['Scenario']: r['Measured'] for r in data['Scorecard'] if r['Sub-system'] == 'Total Power (W)'}
            self.assertEqual(scorecard['ordinary'], 4)
            self.assertEqual(scorecard['retry'], 7)
            for name in ('cv', 'unmarked', 'broken'):
                self.assertNotIn(name, scorecard)
            self.assertTrue(data['HOBL'])  # No mixed name is weighted yet.

            wb = load_workbook(io.BytesIO((study / 'fixture.xlsx').read_bytes()))
            try:
                for name, values, mixed in (('cv', [2, 6, 40], True), ('unmarked', [2, 6], True),
                                            ('broken', [2, 6], True), ('ordinary', [2, 6], False), ('retry', [7], False)):
                    sheet = wb['Power.' + name]
                    rows = {r[0]: r for r in sheet.values}
                    boundary = rows['Metric'].index('Average')
                    self.assertEqual(sorted(rows['scenario_runtime'][1:boundary]), values)
                    for metric in ('scenario_runtime', 'Total Power (W)'):
                        aggregate = rows[metric][boundary]
                        if mixed:
                            self.assertEqual(aggregate, 'Mixed configurations')
                            self.assertIsNone(rows[metric][boundary + 1])
                        else:
                            self.assertIn('AVERAGE(', aggregate)
                summary = {r[0]: r for r in wb['Power Summary'].values}
                self.assertEqual(summary['scenario_runtime'][summary['Metric'].index('cv')], 'Mixed configurations')
            finally:
                wb.close()
            (study / 'Power/cv_002/.PASS').unlink()
            (study / 'Power/cv_002/.FAIL').touch()

            # A matching OpenCV series still qualifies. If a weighted label collides later,
            # do not silently substitute zero or a partial value in the battery-life score.
            for i, value in enumerate((3, 5)):
                add('lvp', i, value, 'msvc')
            matches, _ = generate()
            wb = load_workbook(io.BytesIO((study / 'fixture.xlsx').read_bytes()))
            try:
                sheet = wb['Power.cv']
                index, values = next((i, row) for i, row in enumerate(sheet.values, 1) if row[0] == 'scenario_runtime')
                self.assertEqual(sorted(values[1:3]), [2, 6])
                self.assertIn(f'AVERAGE(B{index}:C{index})', values[3])
            finally:
                wb.close()
            measured = next(r['Measured'] for r in matches['Scorecard'] if r['Scenario Name'] == 'lvp'
                            and r['Sub-system'] == 'Total Power (W)')
            self.assertEqual(measured, 4)
            self.assertTrue(matches['HOBL'])
            add('lvp', 2, 44, 'clang-cl')
            mixed_weighted, _ = generate()
            self.assertFalse(mixed_weighted['HOBL'])
            self.assertEqual(sum(r['Test Name'] == 'lvp' for r in mixed_weighted['Runs']), 3)
