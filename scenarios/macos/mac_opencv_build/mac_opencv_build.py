# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

##
# OpenCV building Workload
##

import logging
import core.app_scenario
from core.parameters import Params
from scenarios.common.opencv_resources.results import defaults, hobl_commit, measure, settings
from scenarios.common.opencv_resources.versions import prepared_group

class MacOpencvBuild(core.app_scenario.Scenario):

    module = __module__.split('.')[-1]
    prep_version = "9"
    resources = module + "_resources"


    # Set default parameters
    defaults(Params, module, windows=False)


    def setUp(self):
        # Get parameters
        self.platform = Params.get('global', 'platform')
        self.config = settings(lambda key: Params.get(self.module, key), windows=False)
        self.revision = hobl_commit(Params.get(self.module, 'hobl_commit'))

        self.target = f"{self.dut_exec_path}/{self.resources}"

        # Test if already set up
        if self.checkPrepStatus([self.module + self.prep_version]):
            logging.info("Preparing for first use.")

            # Create SUDO_ASKPASS helper script to automate sudo password entry
            self._call(["zsh", f"-c \"echo '#!/bin/sh\necho {self.password}' > {self.dut_exec_path}/get_password.sh\""])
            self._call(["zsh", f"-c \"chmod 700 {self.dut_exec_path}/get_password.sh\""])

            # Copy over resources to DUT
            logging.info(f"Uploading test files to {self.target}")
            self._upload(f"scenarios\\MacOS\\{self.module}\\{self.resources}", self.dut_exec_path)
            for name in ('prepare.cmake', 'recipes.cmake', 'inventory.cmake'):
                self._upload(rf"scenarios\common\opencv_resources\{name}", self.target, check_modified=False)

            # Excute prep script
            logging.info("Executing prep, this make take 10-15 minutes...")
            try:
                self._call(["zsh", f"{self.target}/{self.module}_prep.sh"])
            finally:
                self._copy_data_from_remote(self.result_dir)
            self.createPrepStatusControlFile(self.prep_version)

        c = self.config
        self.groups = {}
        for version in c['versions']:
            args = f"{version} {c['build_config']} {c['build_tool']} {c['compiler']}"
            output = self._call(["zsh", f'"{self.target}/{self.module}_prep.sh" {args}'])
            self.groups[version] = prepared_group(output)

        # Call base class setUp() to dump config, call tool callbacks, and start measurment
        core.app_scenario.Scenario.setUp(self)


    def runTest(self):
        def invoke(ref, group, phase, loop):
            args = f"{ref} {group['opencv_commit']} {group['group']} {phase} {loop}"
            return self._call(["zsh", f'"{self.target}/{self.module}_run.sh" {args}'],
                              timeout=3600, expected_exit_code="")

        measure(self.result_dir, self.module, self.testname, self.dut_ip, self.revision,
                self.config, self.groups, invoke)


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

