# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

# Windows Power Throttling control (powercfg /powerthrottling)

from core.parameters import Params
from core.app_scenario import Scenario
import logging


class Tool(Scenario):
    '''
    Opt-in Windows Power Throttling tool (global:tools=+power_throttling).
    Disables Windows background Power Throttling (EcoQoS) for target
    executables via `powercfg /powerthrottling disable /path <exe>` during
    workload execution, then resets only the modified paths on test end or
    crash-recovery cleanup.

    Works zero-config out of the box by auto-discovering common developer
    runtimes and compilers (java, node, dotnet, python, cl, clang, cmake,
    ninja, msbuild, ollama, pwsh) installed on the DUT, and also supports
    explicit `paths` / `apps` overrides for controlled single-binary tests.
    '''
    module = __module__.split('.')[-1]

    # Set default parameters
    Params.setDefault(
        module,
        'paths',
        '',
        desc="Optional semicolon-separated absolute .exe paths to disable Power Throttling for.",
    )
    Params.setDefault(
        module,
        'apps',
        '',
        desc="Optional comma-separated executable names (e.g. 'java.exe,node.exe' or '+rustc.exe' to append to defaults).",
    )
    Params.setDefault(
        module,
        'auto_discover',
        'true',
        desc="Auto-discover installed developer executables on the DUT (true/false).",
    )

    _is_windows = False
    _applied = False
    _script_path = ''

    def _parse_bool_param(self, name, raw):
        val = str(raw).strip().lower()
        if val in ('true', '1', 'yes'):
            return True
        if val in ('false', '0', 'no'):
            return False
        self.error_fail(f"Invalid boolean for {self.module}:{name}='{raw}'")

    def _sanitize_list_param(self, name, raw):
        val = str(raw or '').strip()
        if any(ch in val for ch in ('"', "'", '`', '\r', '\n', '$')):
            self.error_fail(f"Invalid characters in {self.module}:{name}")
        return val

    def initCallback(self, scenario):
        self.scenario = scenario
        self._applied = False
        self._is_windows = self.platform.lower() == "windows"
        if not self._is_windows:
            logging.info("%s: skipping on non-Windows platform (%s)", self.module, self.platform)
            return

        self._paths = self._sanitize_list_param('paths', Params.get(self.module, 'paths'))
        self._apps = self._sanitize_list_param('apps', Params.get(self.module, 'apps'))
        self._auto_discover = self._parse_bool_param('auto_discover', Params.get(self.module, 'auto_discover'))
        if not self._auto_discover and not self._paths:
            self.error_fail(f"{self.module}:auto_discover=false requires {self.module}:paths")

        self._upload(f"utilities\\open_source\\{self.module}.ps1", self.dut_exec_path, check_modified=False)
        self._script_path = f"{self.dut_exec_path}\\{self.module}.ps1"

    def testBeginCallback(self):
        if not self._is_windows:
            return
        logging.info(
            "%s: disabling Windows Power Throttling (auto_discover=%s, apps='%s', paths='%s')",
            self.module, self._auto_discover, self._apps, self._paths,
        )
        args = (
            f'-NoProfile -ExecutionPolicy Bypass -File "{self._script_path}" '
            f'-Action Apply'
        )
        if not self._auto_discover:
            args += ' -NoAutoDiscover'
        if self._apps:
            args += f' -Apps "{self._apps}"'
        if self._paths:
            args += f' -Paths "{self._paths}"'
        self._call(["powershell.exe", args])
        self._applied = True

    def _restore(self, fail_on_exception=True):
        if not self._is_windows or not self._applied:
            return
        logging.info("%s: restoring original Windows Power Throttling settings", self.module)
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
