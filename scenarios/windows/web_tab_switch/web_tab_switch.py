# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

import os
import time
import core.app_scenario
from . import default_params

class WebTabSwitch(core.app_scenario.Scenario):
    """
    Runs browser tab switch test to measure switch power consumption.

    Tab switch steps:
    -Open web browser tabs
    -Switch tab every 60 seconds
    -Stay idle between switches
    -Close web browser

    """

    default_params.run()

    actions = None

    def setUp(self):
        if self.browser != "Edge":
            self.fail("web_tab_switch requires browser=Edge.")

        actions_json = os.path.join(os.path.dirname(__file__), "web_tab_switch.json")
        self.actions = self.load_action_json(actions_json)

        setup_action = self._find_next_type("Setup", json=self.actions)
        if setup_action:
            self.run_actions(setup_action["children"])

        super().setUp()

    def runTest(self):
        runtest_action = self._find_next_type("Run Test", json=self.actions)
        if runtest_action:
            self.run_actions(runtest_action["children"])

    def tearDown(self):
        super().tearDown()

        teardown_action = self._find_next_type("Teardown", json=self.actions)
        if teardown_action:
            self.run_actions(teardown_action["children"])

    def kill(self):
        try:
            self._kill("msedge.exe")
        except:
            pass
        time.sleep(3)
        self._web_replay_kill()