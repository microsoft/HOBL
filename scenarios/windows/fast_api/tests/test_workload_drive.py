# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

"""Exercise host orchestration and interpreter placement without RPC or DUT setup."""
import importlib.util
from pathlib import Path
import subprocess
import sys
import sysconfig
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch


class WorkloadDriveTests(unittest.TestCase):
    volume_a = '11111111-2222-3333-4444-555555555555'
    volume_b = '66666666-7777-8888-9999-aaaaaaaaaaaa'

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
        self.scenario.dut_exec_path = r'C:\hobl_bin'
        self.scenario.result_dir = 'unused'
        self.scenario.prep_status_enable = True
        for name in ('checkPrepStatus', 'createPrepStatusControlFile', '_call', '_upload',
                     '_remote_make_dir', '_copy_data_from_remote'):
            setattr(self.scenario, name, Mock())
        self.scenario._check_remote_file_exists = Mock(return_value=True)

    def test_switch_drives_and_return_to_prepared_default(self):
        s = self.scenario
        markers = {'fast_api11', 'fast_api11_drive_E', 'fast_api11_drive_E_' + self.volume_a}
        s.checkPrepStatus.side_effect = lambda names: names[0] not in markers
        s.createPrepStatusControlFile.side_effect = lambda suffix: markers.add(s.module + suffix)
        for drive, volume, cold in [(None, None, False), ('e:', self.volume_a, True),
                                    ('F:', self.volume_b, True), ('E:', self.volume_a, False),
                                    ('E:', self.volume_b, True), ('E:', self.volume_a, False), ('', None, False)]:
            with self.subTest(drive=drive, volume=volume):
                if drive is not None:
                    self.values['fast_api', 'workload_drive'] = drive
                s._call.reset_mock()
                s._upload.reset_mock()
                s._remote_make_dir.reset_mock()
                s._check_remote_file_exists.reset_mock()
                s._call.return_value = '    \\\\?\\Volume{%s}\\\r\n' % volume
                s.setUp()
                suffix = f'11_drive_v2_{drive[0].upper()}_{volume}' if drive else '11'
                s.checkPrepStatus.assert_called_with(['fast_api' + suffix])
                arg = f' -WorkloadDrive {drive.upper()} -ExpectedVolumeId {volume}' if drive else ''
                expected = [call(['mountvol.exe', f'{drive.upper()}\\ /L'])] if drive else []
                if cold:
                    expected.append(call(['pwsh', f'{s.target}\\fast_api_prep.ps1{arg} -PrepReceipt fast_api{suffix}.ready']))
                self.assertEqual(s._call.call_args_list, expected)
                if drive:
                    receipt = fr'{drive.upper()}\hobl_workloads\fast_api\.venv\fast_api{suffix}.ready'
                    s._check_remote_file_exists.assert_called_once_with(receipt, in_exec_path=False)
                else:
                    s._check_remote_file_exists.assert_not_called()
                self.assertEqual(s._remote_make_dir.call_args_list, [call(s.target)] if cold else [])
                files = set()
                for upload in s._upload.call_args_list:
                    source, dest = upload.args
                    self.assertTrue((Path(__file__).resolve().parents[4] / source).is_file(), source)
                    self.assertEqual(dest, r'C:\hobl_bin\fast_api_resources')
                    files.add(Path(source).name)
                self.assertTrue({'fast_api_run.ps1', 'fast_api_workload.ps1'} <= files)
                self.assertEqual('fast_api_runtime.py' in files, bool(drive))
                if cold:
                    self.assertTrue({'fast_api_prep.ps1', '.vsconfig_arm64', '.vsconfig_x64'} <= files)
                s.runTest()
                self.assertTrue(s._call.call_args.args[0][1].endswith(f' -Workers auto{arg}'))

    def test_missing_venv_receipt_requires_successful_reprep(self):
        s = self.scenario
        self.values['fast_api', 'workload_drive'] = 'E:'
        s._call.return_value = '\\\\?\\Volume{%s}\\' % self.volume_a
        s.checkPrepStatus.return_value = ''  # This physical disk has a DUT-side marker.
        for written in (False, True):
            with self.subTest(written=written):
                s._check_remote_file_exists.side_effect = [False, written]
                if written:
                    s.setUp()
                    s.createPrepStatusControlFile.assert_called_once_with('11_drive_v2_E_' + self.volume_a)
                else:
                    with self.assertRaisesRegex(RuntimeError, 'success marker'):
                        s.setUp()
                    s.createPrepStatusControlFile.assert_not_called()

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
        self.scenario._call.side_effect = ['\\\\?\\Volume{%s}\\' % self.volume_a, RuntimeError('prep failed')]
        with self.assertRaisesRegex(RuntimeError, 'prep failed'):
            self.scenario.setUp()
        self.scenario._check_remote_file_exists.assert_not_called()
        self.scenario.createPrepStatusControlFile.assert_not_called()


@unittest.skipUnless(sysconfig.get_platform() in ('win-amd64', 'win-arm64'), 'Requires native Windows CPython')
class PrivateRuntimeTests(unittest.TestCase):
    def test_venv_uses_staged_interpreter_and_rejects_old_shared_base(self):
        helper = Path(__file__).resolve().parents[1] / 'fast_api_resources' / 'fast_api_runtime.py'
        seed = Path(sys._base_executable)
        version = sys.version.split()[0] + ('-arm' if sysconfig.get_platform() == 'win-arm64' else '')

        with tempfile.TemporaryDirectory(prefix='hobl-fastapi-runtime-') as temp:
            root = Path(temp)
            runtime, venv, old = root / 'python', root / '.venv', root / 'old'
            subprocess.run([seed, '-I', '-S', '-B', helper, 'stage', runtime, version], check=True)
            self.assertFalse((runtime / 'Lib' / 'site-packages').exists())
            self.assertFalse((runtime / 'Scripts').exists())
            subprocess.run([runtime / 'python.exe', '-I', '-m', 'venv', venv], check=True)
            python = venv / 'Scripts' / 'python.exe'
            subprocess.run([python, '-I', '-B', helper, 'verify', runtime, version, '--venv', venv], check=True)
            pip = subprocess.check_output([python, '-I', '-m', 'pip', '--version'], text=True)
            self.assertIn(str(venv).lower(), pip.lower())
            subprocess.run([seed, '-I', '-B', '-m', 'venv', '--without-pip', old], check=True)
            result = subprocess.run([old / 'Scripts' / 'python.exe', '-I', '-B', helper, 'verify',
                                     runtime, version, '--venv', old], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('expected prefix', result.stderr)
