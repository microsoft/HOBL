# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

import core.app_scenario
from core.parameters import Params
import logging
import os
from . import default_params
from .background_cleanup import cleanup_background_processes
import time

# Description:
#   Automatically generated standard scenario.

class ConsrMt10(core.app_scenario.Scenario):
    # Set default parameters:
    prep_scenarios = ["edge_install", "web_prep", "teams_install", "office_install", "productivity_prep"]

    default_params.run()

    module = __module__.split('.')[-1]

    actions = None

    def setUp(self):
        self.addCleanup(self._cleanup_background_processes)
        # Load actions JSON.
        actions_json = os.path.join(os.path.dirname(__file__), "consr_mt_1_0.json")
        self.actions = self.load_action_json(actions_json)

        # Execute Setup actions, if they exist
        setup_action = self._find_next_type("Setup", json=self.actions)
        if setup_action is not None:
            self.run_actions(setup_action["children"])

        # Call base class setUp() to dump config, call tool callbacks, and start measurment
        core.app_scenario.Scenario.setUp(self)


    def runTest(self):
        # Execute Run Test actions, if they exist
        runtest_action = self._find_next_type("Run Test", json=self.actions)
        if runtest_action is not None:
            self.run_actions(runtest_action["children"])
            return

        # If no "Run Test", "Setup", or "Teardown" specified, then just execute the whole list
        setup_action = self._find_next_type("Setup", json=self.actions)
        teardown_action = self._find_next_type("Teardown", json=self.actions)
        if runtest_action is None and setup_action is None and teardown_action is None:
            self.run_actions(self.actions)


    def tearDown(self):
        # Call base class tearDown() to stop measurment, copy back data from DUT, and call tool callbacks
        core.app_scenario.Scenario.tearDown(self)

        # Execute Teardown actions, if they exist
        teardown_action = self._find_next_type("Teardown", json=self.actions)
        if teardown_action is not None:
            self.run_actions(teardown_action["children"])


    def kill(self):
        """Clean up after any stopping point, including failed setup or teardown."""
        cleanup_steps = [
            ("stop and clean up background processes", self._cleanup_background_processes),
            ("dismiss Start menu and overlays", lambda: self._send_text("\ue00c\ue00c")),
            # Close folder windows without terminating the Explorer desktop shell.
            ("close File Explorer windows", lambda: self._call([
                "powershell.exe",
                '-NoProfile -Command "$ErrorActionPreference = \'Stop\'; '
                '$shell = New-Object -ComObject Shell.Application; '
                '@($shell.Windows()) | ForEach-Object { '
                'if ([System.IO.Path]::GetFileName($_.FullName) -ieq \'explorer.exe\') '
                '{ $_.Quit() } }"'
            ])),
            ("close Task Manager", lambda: self._kill("Taskmgr.exe")),
            ("close Snipping Tool", lambda: self._kill("SnippingTool.exe")),
            ("close workload applications", self._kill_applications),
            ("restore perf configuration", self._perf_teardown),
        ]
        for description, cleanup in cleanup_steps:
            try:
                cleanup()
            except Exception:
                logging.exception("consr_mt_1_0 cleanup failed: %s", description)


    def _cleanup_background_processes(self):
        cleanup_background_processes(self)


    def _perf_teardown(self):
        if Params.get(self.module, "perf_run") == "1":
            path = os.path.join(
                os.path.dirname(__file__), "..", "_library", "enterprise_collab",
                "perf_teardown", "perf_teardown.json"
            )
            self.run_actions(self.load_action_json(path))


    def _kill_applications(self):
        for process in (
            "Video.UI.exe",
            "Microsoft.Media.Player.exe",
            "ms-teams.exe",
            "ms-teams.exe",
        ):
            try:
                if self.platform.lower() == "w365":
                    self._run_with_inputinject(
                        f'cmd.exe /c tasklist /nh /fo csv /fi "IMAGENAME eq \'{process}\'"'
                    )
                elif process == "ms-teams.exe":
                    self._kill(process, force=True)
                else:
                    self._kill(process)
            except Exception:
                logging.exception("consr_mt_1_0 cleanup failed: close %s", process)

        time.sleep(3)
        for process in ("msedge.exe", "chrome.exe"):
            try:
                self._kill(process)
            except Exception:
                logging.exception("consr_mt_1_0 cleanup failed: close %s", process)

        time.sleep(3)
        try:
            self._web_replay_kill()
        except Exception:
            logging.exception("consr_mt_1_0 cleanup failed: stop web replay")

        time.sleep(3)
        for process in ("SimpleTimer.exe", "olk.exe Excel.exe Powerpnt.exe Winword.exe"):
            try:
                self._kill(process)
            except Exception:
                logging.exception("consr_mt_1_0 cleanup failed: close %s", process)
