# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

"""Exercise the actual staged Windows tool using a simulated powercfg, never the machine policy."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[3]
BASE = '381b4222-f694-41f0-9685-ff5bb260df2e'
OVERLAY = 'ded574b5-45a0-4f42-8737-46345c09c238'
GUIDS = ('0cc5b647-c1df-4637-891a-dec35c318583', '0cc5b647-c1df-4637-891a-dec35c318584',
         '36687f9e-e3a5-4dbf-b1dc-15eb381c6863', '36687f9e-e3a5-4dbf-b1dc-15eb381c6864',
         '93b8b6dc-0698-4d1c-9ee4-0644e900c85d', 'bae08b81-2d5e-4688-ad6a-13243356654b')


# The fake is a PowerShell function, which takes precedence over powercfg.exe. PATH is
# additionally restricted to the fixture so a future implementation cannot call a real utility.
DRIVER = r'''
$ErrorActionPreference = 'Stop'
function powercfg {
    $scriptArgs = $args
    $policy = Get-Content -LiteralPath 'policy.json' -Raw | ConvertFrom-Json
    $cmd, $scheme, $sub, $key, $value = $scriptArgs
    $global:LASTEXITCODE = 0
    $ac = $policy.$scheme
    switch ($cmd) {
        '/getactivescheme' { 'Power Scheme GUID: ' + $env:PPM_TEST_SCHEME }
        '/qh' {
            "Power Scheme GUID: $scheme"
            if ($null -ne $ac.$key) {
                "Power Setting GUID: $key"
                "Current AC Power Setting Index: 0x{0:x8}" -f $ac.$key
            } elseif ($key -eq $env:PPM_TEST_NONE) {
                "Power Setting GUID: $key"
                "Current AC Power Setting Index: None"
            }
        }
        '/setacvalueindex' {
            if ($sub -ne '54533251-82be-4824-96c1-47b60b740d00' -or $null -eq $ac.$key) {
                throw "Attempted to write an unknown or inherited override: $scriptArgs"
            }
            if ("$scheme/$key/$value" -eq $env:PPM_TEST_FAIL) {
                $global:LASTEXITCODE = 5
                'simulated native write failure'
                return
            }
            if ("$scheme/$key/$value" -eq $env:PPM_TEST_IGNORE) { return }
            $ac.$key = [int]$value
            $policy | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath 'policy.json' -Encoding UTF8
        }
        '/setactive' { if ($scheme -ne $env:PPM_TEST_SCHEME) { throw "Wrong scheme: $scheme" } }
        default { throw "Unexpected powercfg invocation: $scriptArgs" }
    }
}
function Start-Sleep { param($Seconds) }
$env:PATH = (Get-Location).Path
& $env:PPM_TEST_SCRIPT -Action $args[0] -DataDir $env:PPM_TEST_DATA
'''


@unittest.skipUnless(os.name == 'nt', 'Windows PowerShell and read-only CPU-set snapshot required')
class PpmPolicyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='hobl ppm ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        staged = self.root / 'hobl_bin'
        staged.mkdir()
        self.script = staged / 'ppm_tune.ps1'
        shutil.copyfile(ROOT / 'utilities/open_source/ppm_tune.ps1', self.script)
        self.data = self.root / 'hobl_data' / 'ppm_tune'
        self.journal = staged / 'ppm_tune_saved_state.json'
        self.policy = self.root / 'policy.json'
        self.initial = {BASE: dict(zip(GUIDS, (35, 18, 30, 45, 5, 5))),
                        OVERLAY: dict(zip(GUIDS[:3], (15, 0, 10)))}
        self.policy.write_text(json.dumps(self.initial), encoding='utf-8')
        (self.root / 'driver.ps1').write_text(DRIVER, encoding='utf-8')

    def run_tool(self, action, *, ok=True, fail='', ignore=''):
        exe = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
        env = dict(os.environ, PPM_TEST_SCHEME=BASE, PPM_TEST_SCRIPT=str(self.script), PPM_TEST_DATA=str(self.data),
                   PPM_TEST_FAIL=fail, PPM_TEST_IGNORE=ignore, PPM_TEST_NONE=GUIDS[3])
        res = subprocess.run([str(exe), '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                              '-File', str(self.root / 'driver.ps1'), action], cwd=self.root, env=env,
                             text=True, errors='replace', stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=40)
        self.assertEqual(res.returncode == 0, ok, res.stdout)
        return res.stdout

    def policy_values(self):
        return json.loads(self.policy.read_text(encoding='utf-8-sig'))

    def test_separate_overlay_values_missing_overrides_and_fresh_process_recovery(self):
        self.assertIn('PPM FINAL:', self.run_tool('Apply'))
        self.assertEqual(self.policy_values(), {BASE: dict(zip(GUIDS, (100, 100, 0, 0, 2, 2))),
                                                OVERLAY: dict(zip(GUIDS[:3], (100, 100, 0)))})
        original_journal = self.journal.read_bytes()
        self.assertIn('already exists', self.run_tool('Apply', ok=False))
        self.assertEqual(self.journal.read_bytes(), original_journal)
        self.assertTrue((self.data / 'parked_after.txt').is_file())
        shutil.rmtree(self.data)  # Simulate HOBL replacing the previous run's output.
        self.assertIn('PPM RESTORED:', self.run_tool('Restore'))
        self.assertEqual(self.policy_values(), self.initial)
        self.assertFalse(self.journal.exists())
        self.assertIn('No saved PPM state', self.run_tool('Restore'))

    def test_partial_apply_rolls_back_and_restore_failure_keeps_retryable_journal(self):
        self.assertIn('simulated native write failure', self.run_tool(
            'Apply', ok=False, fail=f'{OVERLAY}/{GUIDS[0]}/100'))
        self.assertEqual(self.policy_values(), self.initial)
        self.assertFalse(self.journal.exists())
        self.run_tool('Apply')
        self.run_tool('Restore', ok=False, fail=f'{OVERLAY}/{GUIDS[0]}/15')
        self.assertTrue(self.journal.exists())
        self.assertEqual(self.policy_values()[OVERLAY], {**self.initial[OVERLAY], GUIDS[0]: 100})
        self.run_tool('Restore')
        self.assertEqual(self.policy_values(), self.initial)

    def test_silent_overlay_write_is_rejected_by_readback(self):
        error = self.run_tool('Apply', ok=False, ignore=f'{OVERLAY}/{GUIDS[2]}/0')
        self.assertIn('PPM after mismatch', error)
        self.assertEqual(self.policy_values(), self.initial)
        self.assertFalse(self.journal.exists())


class ToolSelectionTests(unittest.TestCase):
    def test_additive_windows_selection_and_macos_noop(self):
        # Isolate RPC/browser imports; exercise HOBL's actual parameter override parser and tool callbacks.
        rpc, scenario = ModuleType('core.call_rpc'), ModuleType('core.app_scenario')
        scenario.Scenario = object
        with patch.dict(sys.modules, {'core.call_rpc': rpc, 'core.app_scenario': scenario}):
            from core.parameters import Params
            with patch.multiple(Params, fileParams={}, overrides={}, defaults={}, defaultsInfo={}, resolved={}, calculated={}):
                Params.setDefault('global', 'tools', '', multiple=True)
                Params.setParam('global', 'tools', 'power_light')
                Params.setOverrides(['global:tools=+power_mode', 'power_mode:mode=best performance'])
                self.assertEqual(Params.get('global', 'tools'), 'power_light power_mode')
                Params.setOverrides(['global:tools=+ppm_tune', 'ppm_tune:cp_min_cores=77'])
                self.assertEqual(Params.get('global', 'tools'), 'power_light power_mode ppm_tune')
                spec = importlib.util.spec_from_file_location('tools.ppm_tune', ROOT / 'tools/ppm_tune.py')
                tool = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(tool)
                instance = tool.Tool()
                instance._call = Mock()
                instance._upload = Mock()
                instance._check_remote_file_exists = Mock(return_value=True)
                instance.platform = 'macOS'
                instance.initCallback(None)
                instance.testBeginCallback()
                instance.testEndCallback()
                instance.cleanup()
                instance._call.assert_not_called()
                instance._upload.assert_not_called()
                instance.platform = 'Windows'
                instance.dut_exec_path, instance.dut_data_path = r'D:\hobl_bin', r'D:\hobl_data'
                instance.initCallback(None)
                instance.testBeginCallback()
                self.assertIn('-Action Apply -CpMinCores 77 -Epp 0 -SchedPolicy 2', instance._call.call_args.args[0][1])
                instance.testEndCallback()
                self.assertIn('-Action Restore', instance._call.call_args.args[0][1])
                instance.cleanup()
                instance._check_remote_file_exists.assert_called_once_with('ppm_tune_saved_state.json')
