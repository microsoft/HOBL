# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

# Opt-in Windows Processor Power Management (PPM) tuning tool

from core.parameters import Params
from core.app_scenario import Scenario
import logging


class Tool(Scenario):
    '''
    Opt-in Windows PPM tuning tool (global:tools=+ppm_tune).
    Temporarily adjusts AC core parking minimum cores (CPMINCORES/CPMINCORES1),
    energy performance preference (PERFEPP/PERFEPP1), and heterogeneous
    scheduling policy (SCHEDPOLICY/SHORTSCHEDPOLICY), then restores original
    values on test end/cleanup.
    '''
    module = __module__.split('.')[-1]

    # Set default parameters
    Params.setDefault(module, 'cp_min_cores', '100', desc="Core parking min cores % for Class 0 and Class 1 (0-100).")
    Params.setDefault(module, 'epp', '0', desc="Energy Performance Preference for Class 0 and Class 1 (0-100; 0=max performance).")
    Params.setDefault(module, 'sched_policy', '2', desc="Heterogeneous thread scheduling policy for normal and short threads (0-5; 2=prefer performant).")

    # Get parameters
    cp_min_cores = Params.get(module, 'cp_min_cores')
    epp = Params.get(module, 'epp')
    sched_policy = Params.get(module, 'sched_policy')

    _is_windows = False
    _script_path = ''

    def _parse_int_param(self, name, raw, low, high):
        try:
            val = int(str(raw).strip())
        except ValueError:
            self.error_fail(f"Invalid integer for {self.module}:{name}='{raw}'")
        if not (low <= val <= high):
            self.error_fail(f"{self.module}:{name}={val} out of range [{low}, {high}]")
        return val

    def initCallback(self, scenario):
        self.scenario = scenario
        self._is_windows = self.platform.lower() == "windows"
        if not self._is_windows:
            logging.info("ppm_tune: skipping on non-Windows platform (%s)", self.platform)
            return

        self._cp_min_cores = self._parse_int_param('cp_min_cores', self.cp_min_cores, 0, 100)
        self._epp = self._parse_int_param('epp', self.epp, 0, 100)
        self._sched_policy = self._parse_int_param('sched_policy', self.sched_policy, 0, 5)

        self._upload("utilities\\open_source\\ppm_tune.ps1", self.dut_exec_path, check_modified=False)
        self._script_path = f"{self.dut_exec_path}\\ppm_tune.ps1"

    def testBeginCallback(self):
        if not self._is_windows:
            return
        logging.info(
            "ppm_tune: applying AC PPM settings (cp_min_cores=%d, epp=%d, sched_policy=%d)",
            self._cp_min_cores, self._epp, self._sched_policy,
        )
        args = (
            f'-NoProfile -ExecutionPolicy Bypass -File "{self._script_path}" '
            f'-Action Apply -CpMinCores {self._cp_min_cores} '
            f'-Epp {self._epp} -SchedPolicy {self._sched_policy}'
        )
        self._call(["powershell.exe", f'{args} -DataDir "{self.dut_data_path}\\ppm_tune"'])

    def testEndCallback(self):
        if self._is_windows:
            logging.info("ppm_tune: restoring and verifying original AC PPM settings")
            self._restore(self._script_path)

    def _restore(self, script_path):
        args = (f'-NoProfile -ExecutionPolicy Bypass -File "{script_path}" -Action Restore '
                f'-DataDir "{self.dut_data_path}\\ppm_tune"')
        self._call(["powershell.exe", args])

    def dataReadyCallback(self):
        return

    def cleanup(self):
        # Recovery must also work on a fresh Tool instance after an interrupted RPC.
        if self.platform.lower() == 'windows' and self._check_remote_file_exists('ppm_tune_saved_state.json'):
            self._restore(f'{self.dut_exec_path}\\ppm_tune.ps1')
