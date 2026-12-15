# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch


class StopBotsTests(unittest.TestCase):
    def setUp(self):
        parameters = types.ModuleType('core.parameters')
        parameters.Params = Mock()
        self.params = parameters.Params
        self.params.get.return_value = 'MY-Test-001'
        path = Path(__file__).resolve().parents[1] / 'code_20HKKFU.py'
        spec = importlib.util.spec_from_file_location('zoom_stop_bots', path)
        self.module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {'core.parameters': parameters}):
            spec.loader.exec_module(self.module)
        self.scenario = Mock()
        self.script = path.parents[6] / 'utilities' / 'proprietary' / 'ZoomBots' / 'stop-bots.ps1'
        patcher = patch.object(self.module.Path, 'is_file', return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_stops_only_dut_project_on_host(self):
        self.module.run(self.scenario)
        call = self.scenario._host_call.call_args
        self.assertEqual(call.args[0], (
            'powershell.exe -NoProfile -NonInteractive -OutputFormat Text -ExecutionPolicy Bypass '
            f'-File "{self.script}" -ProjectName "MY-Test-001" 2>&1'
        ))
        self.assertEqual(call.kwargs, {
            'cwd': str(self.script.parent), 'expected_exit_code': '0',
            'blocking': True, 'timeout': 1800, 'output': True,
        })
        self.params.get.assert_called_once_with('global', 'dut_name')
        self.scenario._call.assert_not_called()

    def test_missing_stop_script_does_not_launch(self):
        with patch.object(self.module.Path, 'is_file', return_value=False):
            with self.assertRaisesRegex(FileNotFoundError, 'stop script not found'):
                self.module.run(self.scenario)
        self.scenario._host_call.assert_not_called()

    def test_host_failure_propagates(self):
        self.scenario._host_call.side_effect = RuntimeError('Host call failed')
        with self.assertRaisesRegex(RuntimeError, 'Host call failed'):
            self.module.run(self.scenario)


if __name__ == '__main__':
    unittest.main()
