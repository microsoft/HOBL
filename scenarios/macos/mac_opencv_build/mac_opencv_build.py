# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

##
# OpenCV building Workload
##

import logging
import core.app_scenario
from core.parameters import Params
from scenarios.common.opencv_resources.versions import measurements, prepared_commit, selected_versions

class MacOpencvBuild(core.app_scenario.Scenario):

    module = __module__.split('.')[-1]
    prep_version = "8"
    resources = module + "_resources"


    # Set default parameters
    Params.setDefault(module, 'loops', '1')
    Params.setDefault(module, 'opencv_version', 'both', desc='both (4.x and 5.x), one branch, a release, or a full commit SHA')


    def setUp(self):
        # Get parameters
        self.platform = Params.get('global', 'platform')
        self.loops = int(Params.get(self.module, 'loops'))
        versions = selected_versions(Params.get(self.module, 'opencv_version'))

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
            self._upload(r"scenarios\common\opencv_resources\prepare.cmake", self.target, check_modified=False)

            # Excute prep script
            logging.info("Executing prep, this make take 10-15 minutes...")
            try:
                self._call(["zsh", f"{self.target}/{self.module}_prep.sh"])
            finally:
                self._copy_data_from_remote(self.result_dir)
            self.createPrepStatusControlFile(self.prep_version)

        self.revisions = {}
        for version in versions:
            output = self._call(["zsh", f'"{self.target}/{self.module}_prep.sh" {version}'])
            self.revisions[version] = prepared_commit(output)

        # Call base class setUp() to dump config, call tool callbacks, and start measurment
        core.app_scenario.Scenario.setUp(self)


    def runTest(self):
        for version, commit, loop, suffix in measurements(self.revisions, self.loops):
            logging.info(f"Building OpenCV {version} at {commit}, loop {loop}")
            self._call(["zsh", f'"{self.target}/{self.module}_run.sh" {version} {commit} {loop} {suffix}'.rstrip()])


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

