import runpy
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


class PowerThrottlingToolTests(unittest.TestCase):
    def _make_tool(self, platform='Windows', **overrides):
        class BaseScenario:
            def error_fail(self, msg):
                raise RuntimeError(msg)

        fw = SimpleNamespace(Scenario=BaseScenario)
        values = dict(paths='', apps='', auto_discover='true')
        values.update(overrides)
        params = Mock(get=lambda module, key: values[key])
        modules = {
            'core': SimpleNamespace(app_scenario=fw),
            'core.app_scenario': fw,
            'core.parameters': SimpleNamespace(Params=params),
        }
        tool_path = Path(__file__).resolve().parents[1] / 'power_throttling.py'
        with patch.dict(sys.modules, modules):
            Tool = runpy.run_path(str(tool_path), run_name='power_throttling')['Tool']
        t = Tool.__new__(Tool)
        t.platform = platform
        t.dut_exec_path = r'C:\hobl_bin'
        t._upload = Mock()
        t._call = Mock()
        return t

    def test_default_zero_config_apply_and_restore(self):
        t = self._make_tool()
        t.initCallback(Mock())
        t._upload.assert_called_once_with(
            r'utilities\open_source\power_throttling.ps1',
            r'C:\hobl_bin',
            check_modified=False,
        )
        t.testBeginCallback()
        apply_cmd = t._call.call_args[0][0][1]
        self.assertIn('-Action Apply', apply_cmd)
        self.assertIn('-AutoDiscover:$true', apply_cmd)
        self.assertNotIn('-Apps', apply_cmd)
        self.assertNotIn('-Paths', apply_cmd)

        t.testEndCallback()
        restore_cmd = t._call.call_args[0][0][1]
        self.assertIn('-Action Restore', restore_cmd)

    def test_explicit_paths_without_auto_discover(self):
        t = self._make_tool(paths=r'E:\hobl-petclinic-volume\jdk\bin\java.exe', auto_discover='false')
        t.initCallback(Mock())
        t.testBeginCallback()
        apply_cmd = t._call.call_args[0][0][1]
        self.assertIn('-AutoDiscover:$false', apply_cmd)
        self.assertIn(r'-Paths "E:\hobl-petclinic-volume\jdk\bin\java.exe"', apply_cmd)

    def test_auto_discover_false_without_paths_rejected(self):
        t = self._make_tool(paths='', auto_discover='false')
        with self.assertRaisesRegex(RuntimeError, 'requires power_throttling:paths'):
            t.initCallback(Mock())

    def test_non_windows_is_noop(self):
        t = self._make_tool(platform='MacOS')
        t.initCallback(Mock())
        t.testBeginCallback()
        t.testEndCallback()
        t._upload.assert_not_called()
        t._call.assert_not_called()

    def test_cleanup_crash_recovery_runs_restore(self):
        t = self._make_tool()
        t.cleanup()
        self.assertEqual(t._call.call_count, 1)
        cmd = t._call.call_args[0][0][1]
        self.assertIn('-Action Restore', cmd)
        self.assertFalse(t._call.call_args[1].get('fail_on_exception', True))


if __name__ == '__main__':
    unittest.main()
