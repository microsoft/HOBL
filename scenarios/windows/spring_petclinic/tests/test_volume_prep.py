import runpy
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


class VolumePrepTests(unittest.TestCase):
    def setUp(self):
        fw = SimpleNamespace(Scenario=type('Scenario', (), {'setUp': lambda self: None}))
        values = dict(platform='Windows', loops='1', workspace_drive='e:', workspace_filesystem='ReFS')
        params = Mock(get=lambda module, key: values[key])
        modules = {'core': SimpleNamespace(app_scenario=fw), 'core.app_scenario': fw,
                   'core.parameters': SimpleNamespace(Params=params)}
        with patch.dict(sys.modules, modules):
            SpringPetClinic = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'spring_petclinic.py'),
                                            run_name='spring_petclinic')['SpringPetClinic']
        self.scenario = s = SpringPetClinic.__new__(SpringPetClinic)
        s.dut_exec_path, s.result_dir, s.prep_status_enable = 'bin', 'results', True
        self.volume = '00000000-0000-0000-0000-000000000001'
        s._call = Mock(side_effect=lambda cmd, **kw: '\\\\?\\Volume{' + self.volume + '}\\'
                       if '-Command' in cmd[1] else '')
        self.prepared = set()
        s.checkPrepStatus = lambda keys: keys[0] not in self.prepared
        s.createPrepStatusControlFile = lambda suffix: self.prepared.add(s.module + suffix)
        s._check_remote_file_exists = Mock(return_value=True)
        s._copy_data_from_remote = Mock()
        s._upload = Mock()

    def test_reuse_requires_same_volume_and_receipt(self):
        s = self.scenario
        s.setUp()
        s.setUp()
        self.assertEqual(s._upload.call_count, 1)
        self.volume = '00000000-0000-0000-0000-000000000002'
        s.setUp()
        self.assertEqual(s._upload.call_count, 2)
        self.assertIn(self.volume, s.drive_arg)
        self.assertIn('-expectedFileSystem REFS', s.drive_arg)
        s._check_remote_file_exists.side_effect = [False, True]
        s.setUp()
        self.assertEqual(s._upload.call_count, 3)

    def test_unsuccessful_prep_not_cached(self):
        self.scenario._check_remote_file_exists.return_value = False
        with self.assertRaisesRegex(RuntimeError, 'Missing PetClinic prep receipt'):
            self.scenario.setUp()
        self.assertFalse(self.prepared)
