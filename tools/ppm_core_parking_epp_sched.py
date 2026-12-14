# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

# Windows Processor Power Management (PPM): core parking, EPP, and scheduling

from core.parameters import Params
from core.app_scenario import Scenario
import logging


class Tool(Scenario):
    '''
    Opt-in Windows PPM tool (global:tools=+ppm_core_parking_epp_sched).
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
    _applied = False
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
        self._applied = False
        self._is_windows = self.platform.lower() == "windows"
        if not self._is_windows:
            logging.info("%s: skipping on non-Windows platform (%s)", self.module, self.platform)
            return

        self._cp_min_cores = self._parse_int_param('cp_min_cores', self.cp_min_cores, 0, 100)
        self._epp = self._parse_int_param('epp', self.epp, 0, 100)
        self._sched_policy = self._parse_int_param('sched_policy', self.sched_policy, 0, 5)

        self._upload(f"utilities\\open_source\\{self.module}.ps1", self.dut_exec_path, check_modified=False)
        self._script_path = f"{self.dut_exec_path}\\{self.module}.ps1"

    def testBeginCallback(self):
        if not self._is_windows:
            return
        logging.info(
            "%s: applying AC PPM settings (cp_min_cores=%d, epp=%d, sched_policy=%d)",
            self.module, self._cp_min_cores, self._epp, self._sched_policy,
        )
        args = (
            f'-NoProfile -ExecutionPolicy Bypass -File "{self._script_path}" '
            f'-Action Apply -CpMinCores {self._cp_min_cores} '
            f'-Epp {self._epp} -SchedPolicy {self._sched_policy}'
        )
        self._call(["powershell.exe", args])
        self._applied = True

    def _restore(self, fail_on_exception=True):
        if not self._is_windows or not self._applied:
            return
        logging.info("%s: restoring original AC PPM settings", self.module)
        args = f'-NoProfile -ExecutionPolicy Bypass -File "{self._script_path}" -Action Restore'
        self._call(["powershell.exe", args], fail_on_exception=fail_on_exception)
        self._applied = False

    def testEndCallback(self):
        self._restore(fail_on_exception=True)

    def dataReadyCallback(self):
        return

    def cleanup(self):
        logging.debug("%s: cleanup", self.module)
        if self._applied:
            self._restore(fail_on_exception=False)
            return

        # Crash-recovery path: HOBL may invoke cleanup() on a fresh Tool instance
        # without calling initCallback()/testBeginCallback(). Restore from any
        # persisted saved_state.json left on the DUT (no-op if already restored).
        is_windows = self._is_windows or str(getattr(self, 'platform', '')).lower() == 'windows'
        dut_exec_path = getattr(self, 'dut_exec_path', '')
        script_path = self._script_path or (f"{dut_exec_path}\\{self.module}.ps1" if dut_exec_path else '')
        if not is_windows or not script_path:
            return
        cmd = (
            f'-NoProfile -ExecutionPolicy Bypass -Command '
            f'"if (Test-Path -LiteralPath \'{script_path}\') {{ & \'{script_path}\' -Action Restore }}"'
        )
        self._call(["powershell.exe", cmd], fail_on_exception=False)
