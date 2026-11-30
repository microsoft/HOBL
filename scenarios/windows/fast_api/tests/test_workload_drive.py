# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

"""Exercise host orchestration without HOBL initialization, RPC or a DUT."""
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch


class WorkloadDriveTests(unittest.TestCase):
    def setUp(self):
        app = SimpleNamespace(Scenario=unittest.TestCase)
        self.values = {('global', 'platform'): 'Windows', ('fast_api', 'loops'): '1'}
        params = SimpleNamespace(
            setDefault=lambda section, key, val, **kw: self.values.setdefault((section, key), val),
            get=lambda section, key: self.values[section, key],
        )
        modules = {'core': SimpleNamespace(app_scenario=app), 'core.app_scenario': app,
                   'core.parameters': SimpleNamespace(Params=params)}
        spec = importlib.util.spec_from_file_location('fast_api', Path(__file__).parents[1] / 'fast_api.py')
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, modules):
            spec.loader.exec_module(module)
        self.scenario = module.FastApi()
        self.scenario.dut_exec_path = r'E:\hobl_bin'
        self.scenario.result_dir = 'unused'
        for name in ('checkPrepStatus', 'createPrepStatusControlFile', '_call', '_upload',
                     '_remote_make_dir', '_copy_data_from_remote'):
            setattr(self.scenario, name, Mock())

    def test_switch_drives_and_return_to_prepared_default(self):
        s = self.scenario
        markers = {'fast_api11'}  # A DUT already prepared by main.
        s.checkPrepStatus.side_effect = lambda names: names[0] not in markers
        s.createPrepStatusControlFile.side_effect = lambda suffix: markers.add(s.module + suffix)
        for drive, suffix, cold in [(None, '11', False), ('e:', '11_drive_E', True),
                                    ('F:', '11_drive_F', True), ('E:', '11_drive_E', False), ('', '11', False)]:
            with self.subTest(drive=drive):
                if drive is not None:
                    self.values['fast_api', 'workload_drive'] = drive
                s._call.reset_mock()
                s._upload.reset_mock()
                s._remote_make_dir.reset_mock()
                s.setUp()
                s.checkPrepStatus.assert_called_with(['fast_api' + suffix])
                arg = f' -WorkloadDrive {drive.upper()}' if drive else ''
                prep = ['pwsh', f'{s.target}\\fast_api_prep.ps1{arg}']
                self.assertEqual(s._call.call_args_list, [call(prep)] if cold else [])
                self.assertEqual(s._remote_make_dir.call_args_list, [call(s.target)] if cold else [])
                files = set()
                for upload in s._upload.call_args_list:
                    source, dest = upload.args
                    self.assertTrue((Path(__file__).resolve().parents[4] / source).is_file(), source)
                    self.assertEqual(dest, r'E:\hobl_bin\fast_api_resources')
                    files.add(Path(source).name)
                self.assertTrue({'fast_api_run.ps1', 'fast_api_workload.ps1'} <= files)
                if cold:
                    self.assertTrue({'fast_api_prep.ps1', '.vsconfig_arm64', '.vsconfig_x64'} <= files)
                s.runTest()
                self.assertTrue(s._call.call_args.args[0][1].endswith(f' -Workers auto{arg}'))
        self.assertEqual(markers, {'fast_api11', 'fast_api11_drive_E', 'fast_api11_drive_F'})

    def test_invalid_selector_fails_before_dut_access(self):
        for value in (r'E:\checkout', r'\\server\share', 'E: -OtherOption'):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'workload_drive'):
                self.values['fast_api', 'workload_drive'] = value
                self.scenario.setUp()
        self.scenario.checkPrepStatus.assert_not_called()
        self.scenario._upload.assert_not_called()
        self.scenario._call.assert_not_called()

    def test_failed_drive_prep_does_not_create_marker(self):
        self.values['fast_api', 'workload_drive'] = 'E:'
        self.scenario.checkPrepStatus.return_value = 'missing'
        self.scenario._call.side_effect = RuntimeError('drive unavailable')
        with self.assertRaisesRegex(RuntimeError, 'unavailable'):
            self.scenario.setUp()
        self.scenario.createPrepStatusControlFile.assert_not_called()
