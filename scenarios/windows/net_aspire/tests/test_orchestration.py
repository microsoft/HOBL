# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch


class OrchestrationTests(unittest.TestCase):
    def setUp(self):
        core = types.ModuleType('core')
        app = types.ModuleType('core.app_scenario')
        app.Scenario = type('Scenario', (), {'setUp': lambda self: None, 'tearDown': lambda self: None})
        core.app_scenario = app
        parameters = types.ModuleType('core.parameters')
        parameters.Params = type('Params', (), {
            'setDefault': staticmethod(lambda *args, **kwargs: None),
            'get': Mock(),
        })
        spec = importlib.util.spec_from_file_location('net_aspire', Path(__file__).parents[1] / 'net_aspire.py')
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {'core': core, 'core.app_scenario': app, 'core.parameters': parameters}):
            spec.loader.exec_module(module)
        self.values = {'platform': 'Windows', 'loops': '1', 'binlog': '0', 'workload_drive': ''}
        module.Params.get.side_effect = lambda section, key: self.values[key]
        self.scenario = module.NetAspire()
        self.scenario.dut_exec_path = r'D:\hobl_bin'
        self.scenario.result_dir = 'unused'
        for name in ('_upload', '_call', '_copy_data_from_remote', 'createPrepStatusControlFile'):
            setattr(self.scenario, name, Mock())
        self.scenario.checkPrepStatus = Mock(return_value=True)

    def test_selected_drive_reaches_each_phase_with_its_own_prep_marker(self):
        self.values.update(workload_drive='e:\\', binlog='1')
        self.scenario.setUp()
        self.scenario.runTest()
        self.scenario.tearDown()
        self.scenario.checkPrepStatus.assert_called_once_with([
            'net_aspire' + self.scenario.prep_version + '_E',
        ])
        self.scenario.createPrepStatusControlFile.assert_called_once_with(self.scenario.prep_version + '_E')
        commands = [call.args[0][1] for call in self.scenario._call.call_args_list]
        self.assertEqual(len(commands), 3)
        self.assertTrue(all(' -WorkloadDrive E:' in command for command in commands))
        self.assertIn(' -binlog', commands[1])
        self.assertNotIn(' -binlog', commands[0] + commands[2])

    def test_default_and_script_drive_reuse_the_default_prep(self):
        for drive in ('', 'D', 'd:', 'D:\\'):
            with self.subTest(drive=drive):
                self.values['workload_drive'] = drive
                self.scenario.checkPrepStatus.reset_mock()
                self.scenario._call.reset_mock()
                self.scenario.setUp()
                self.scenario.runTest()
                self.scenario.tearDown()
                self.scenario.checkPrepStatus.assert_called_once_with([
                    'net_aspire' + self.scenario.prep_version,
                ])
                for call in self.scenario._call.call_args_list:
                    self.assertNotIn('-WorkloadDrive', call.args[0][1])
                    self.assertNotIn('-binlog', call.args[0][1])

    def test_resources_are_uploaded_even_when_prep_is_skipped(self):
        self.scenario.checkPrepStatus.return_value = False
        self.scenario.setUp()
        self.scenario._upload.assert_called_once()
        self.scenario._call.assert_not_called()
        self.scenario.createPrepStatusControlFile.assert_not_called()

    def test_invalid_drive_is_rejected_before_upload_or_execution(self):
        for drive in ('E:\\folder', r'\\server\share', 'EE:', 'E:;exit'):
            with self.subTest(drive=drive):
                self.values['workload_drive'] = drive
                with self.assertRaises(ValueError):
                    self.scenario.setUp()
                self.scenario._upload.assert_not_called()
                self.scenario._call.assert_not_called()

    def test_failed_prep_copies_logs_without_marking_success(self):
        self.scenario._call.side_effect = RuntimeError('prep failed')
        with self.assertRaisesRegex(RuntimeError, 'prep failed'):
            self.scenario.setUp()
        self.scenario._copy_data_from_remote.assert_called_once_with('unused')
        self.scenario.createPrepStatusControlFile.assert_not_called()


if __name__ == '__main__':
    unittest.main()
