# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

##
# OpenCV building Workload
##

import logging
import core.app_scenario
from core.parameters import Params
from scenarios.common.opencv_resources.deployment import capture_generated, prepare_groups, stage_resources
from scenarios.common.opencv_resources.results import defaults, hobl_version, measure, settings
from scenarios.common.opencv_resources.parts_study import collect_parts
from scenarios.common.opencv_resources.retention import cleanup_after_pass, register_tree

class MacOpencvBuild(core.app_scenario.Scenario):

    module = __module__.split('.')[-1]
    prep_version = "9"
    resources = module + "_resources"
    after_pass = cleanup_after_pass


    # Set default parameters
    defaults(Params, module, windows=False)


    def setUp(self):
        # Get parameters
        self.platform = Params.get('global', 'platform')
        self.config = settings(lambda key: Params.get(self.module, key), windows=False)
        self.host_version = hobl_version()

        self.target = stage_resources(self, windows=False)

        # Test if already set up
        if self.checkPrepStatus([self.module + self.prep_version]):
            logging.info("Preparing for first use.")

            # Create SUDO_ASKPASS helper script to automate sudo password entry
            self._call(["zsh", f"-c \"echo '#!/bin/sh\necho {self.password}' > {self.dut_exec_path}/get_password.sh\""])
            self._call(["zsh", f"-c \"chmod 700 {self.dut_exec_path}/get_password.sh\""])

            # Excute prep script
            logging.info("Executing prep, this make take 10-15 minutes...")
            try:
                self._call(["zsh", f"{self.target}/{self.module}_prep.sh"])
            finally:
                self._copy_data_from_remote(self.result_dir)
            self.createPrepStatusControlFile(self.prep_version)

        c = self.config
        def configure(version, parts=False):
            args = f"{version} {c['build_config']} {c['build_tool']} {c['compiler']}"
            if parts or 'modules' in c or 'cmake_defines' in c:
                args += ' parts' if parts else ' OFF'
            if 'modules' in c or 'cmake_defines' in c:
                args += f' "{c.get("modules", "")}"'
            if 'cmake_defines' in c:
                args += f' "{c["cmake_defines"]}"'
            return register_tree(self, self._call(["zsh", f'"{self.target}/{self.module}_prep.sh" {args}']))

        self.groups = prepare_groups(self, configure)
        self.configure_version = configure

        # Call base class setUp() to dump config, call tool callbacks, and start measurment
        core.app_scenario.Scenario.setUp(self)


    def runTest(self):
        def invoke(ref, group, phase, loop):
            args = f"{ref} {group['opencv_commit']} {group['group']} {phase} {loop} {self.config['workspace_volume']}"
            return self._call(["zsh", f'"{self.target}/{self.module}_run.sh" {args}'],
                              timeout=3600, expected_exit_code="")

        self.all_loops_passed = measure(self.result_dir, self.module, self.testname, self.dut_ip, self.host_version,
                                        self.config, self.groups, invoke, lambda group: capture_generated(self, group))
        collect_parts(self, invoke)


    def tearDown(self):
        logging.info("Performing teardown.")
        # Call base class tearDown() to stop measurment, copy back data from DUT, and call tool callbacks
        core.app_scenario.Scenario.tearDown(self)


    def kill(self):
        return
        try:
            logging.debug("Killing command shell")
            # self._kill("zsh")
        except:
            pass
