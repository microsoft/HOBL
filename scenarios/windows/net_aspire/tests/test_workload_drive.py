# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

"""Exercise drive selection without RPC, installers, or a lab DUT."""
import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


class WorkloadDriveTests(unittest.TestCase):
    volume_a = '11111111-2222-3333-4444-555555555555'
    volume_b = '66666666-7777-8888-9999-aaaaaaaaaaaa'

    def setUp(self):
        app = SimpleNamespace(Scenario=type('Scenario', (), {
            'setUp': lambda self: None, 'tearDown': lambda self: None,
        }))
        self.values = {('global', 'platform'): 'Windows', ('net_aspire', 'loops'): '1'}
        params = SimpleNamespace(
            setDefault=lambda section, key, value, **kw: self.values.setdefault((section, key), value),
            get=lambda section, key: self.values[section, key],
        )
        modules = {'core': SimpleNamespace(app_scenario=app), 'core.app_scenario': app,
                   'core.parameters': SimpleNamespace(Params=params)}
        spec = importlib.util.spec_from_file_location('net_aspire', Path(__file__).parents[1] / 'net_aspire.py')
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, modules):
            spec.loader.exec_module(module)
        self.scenario = module.NetAspire()
        self.scenario.dut_exec_path = r'D:\hobl_bin'
        self.scenario.result_dir = 'unused'
        self.scenario.prep_status_enable = True
        for name in ('checkPrepStatus', 'createPrepStatusControlFile', '_call', '_upload',
                     '_remote_make_dir', '_copy_data_from_remote'):
            setattr(self.scenario, name, Mock())
        self.scenario.checkPrepStatus.return_value = 'missing'
        self.scenario._call.return_value = '\\\\?\\Volume{%s}\\' % self.volume_a
        self.scenario._check_remote_file_exists = Mock(return_value=True)

    def test_default_reuses_prep_and_refreshes_runners_without_replacing_resources(self):
        s = self.scenario
        s.checkPrepStatus.return_value = ''
        s.setUp()
        s.checkPrepStatus.assert_called_once_with([s.module + s.prep_version])
        s._call.assert_not_called()
        s._check_remote_file_exists.assert_not_called()
        s._remote_make_dir.assert_called_once_with(r'D:\hobl_bin\net_aspire_resources')
        for upload in s._upload.call_args_list:
            source, destination = upload.args
            self.assertTrue((Path(__file__).resolve().parents[4] / source).is_file(), source)
            self.assertEqual(destination, s.target)
            self.assertFalse(upload.kwargs['check_modified'])
        s.runTest()
        s.tearDown()
        for rpc in s._call.call_args_list:
            self.assertNotIn('-WorkloadDrive', rpc.args[0][1])

    def test_selected_drive_reaches_prep_run_and_teardown(self):
        s = self.scenario
        self.values['net_aspire', 'workload_drive'] = ' e: '
        s.setUp()
        prep = s._call.call_args.args[0][1]
        self.assertIn('net_aspire_prep.ps1', prep)
        self.assertIn('-PrepReceipt', prep)
        s.runTest()
        s.tearDown()
        scripts = [rpc.args[0][1] for rpc in s._call.call_args_list if rpc.args[0][0] == 'pwsh']
        self.assertEqual(len(scripts), 3)
        for script in scripts:
            self.assertIn(r'D:\hobl_bin\net_aspire_resources', script)
            self.assertIn('-WorkloadDrive E:', script)
            self.assertIn('-ExpectedVolumeId ' + self.volume_a, script)

    def test_switching_drives_and_reformatted_volume_keeps_independent_prep(self):
        s = self.scenario
        markers = {s.module + s.prep_version}
        s.checkPrepStatus.side_effect = lambda names: names[0] not in markers
        s.createPrepStatusControlFile.side_effect = lambda suffix: markers.add(s.module + suffix)
        for drive, volume, cold in [('', None, False), ('E:', self.volume_a, True),
                                    ('F:', self.volume_b, True), ('e:', self.volume_a, False),
                                    ('E:', self.volume_b, True), ('E:', self.volume_a, False),
                                    ('', None, False)]:
            with self.subTest(drive=drive, volume=volume):
                self.values['net_aspire', 'workload_drive'] = drive
                s._call.reset_mock()
                s._call.return_value = '    \\\\?\\Volume{%s}\\\r\n' % volume
                s.setUp()
                self.assertEqual(any('net_aspire_prep.ps1' in rpc.args[0][1]
                                     for rpc in s._call.call_args_list), cold)

    def test_missing_checkout_receipt_requires_successful_reprep(self):
        s = self.scenario
        self.values['net_aspire', 'workload_drive'] = 'E:'
        s.checkPrepStatus.return_value = ''
        s._check_remote_file_exists.side_effect = [False, False]
        with self.assertRaisesRegex(RuntimeError, 'success marker'):
            s.setUp()
        s.createPrepStatusControlFile.assert_not_called()
        s._check_remote_file_exists.side_effect = [False, True]
        s.setUp()
        arguments = s._call.call_args.args[0][1].split()
        receipt = arguments[arguments.index('-PrepReceipt') + 1]
        s._check_remote_file_exists.assert_called_with(
            fr'E:\hobl_workloads\net_aspire\aspire\{receipt}', in_exec_path=False)
        s.createPrepStatusControlFile.assert_called_once()

    def test_invalid_drive_is_rejected_before_dut_access(self):
        for drive in (r'E:\checkout', r'\\server\share', 'E: -OtherOption', 'E:\nOtherOption'):
            with self.subTest(drive=drive), self.assertRaisesRegex(ValueError, 'workload_drive'):
                self.values['net_aspire', 'workload_drive'] = drive
                self.scenario.setUp()
        self.scenario._call.assert_not_called()
        self.scenario._upload.assert_not_called()
        self.scenario.checkPrepStatus.assert_not_called()

    def test_unidentified_volume_fails_before_upload(self):
        self.values['net_aspire', 'workload_drive'] = 'E:'
        self.scenario._call.return_value = 'The system cannot find the file specified.'
        with self.assertRaisesRegex(RuntimeError, 'Cannot identify'):
            self.scenario.setUp()
        self.scenario._upload.assert_not_called()
        self.scenario.createPrepStatusControlFile.assert_not_called()

    def test_failed_prep_collects_logs_without_success_marker(self):
        self.values['net_aspire', 'workload_drive'] = 'E:'
        self.scenario._call.side_effect = ['\\\\?\\Volume{%s}\\' % self.volume_a, RuntimeError('prep failed')]
        with self.assertRaisesRegex(RuntimeError, 'prep failed'):
            self.scenario.setUp()
        self.scenario._copy_data_from_remote.assert_called_once_with('unused')
        self.scenario.createPrepStatusControlFile.assert_not_called()

    @unittest.skipUnless(sys.platform == 'win32' and shutil.which('pwsh'), 'Requires Windows PowerShell 7')
    def test_powershell_paths_and_lifecycle(self):
        script = Path(__file__).with_name('Test-WorkloadDrive.ps1')
        result = subprocess.run([shutil.which('pwsh'), '-NoProfile', '-File', str(script)],
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
