# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

##
# Fast API building Workload
##

import logging
import os
import core.app_scenario
from core.parameters import Params
from datetime import datetime

class SpringPetClinic(core.app_scenario.Scenario):

    module = __module__.split('.')[-1]
    prep_version = "9"
    resources = module + "_resources"


    # Set default parameters
    Params.setDefault(module, 'loops', '5')


    def setUp(self):
        # Get parameters
        self.platform = Params.get('global', 'platform')
        self.loops = Params.get(self.module, 'loops')

        self.target = f"{self.dut_exec_path}\\{self.resources}"

        # The prep marker can outlive the resources it was created for.
        if self.checkPrepStatus([self.module + self.prep_version]) or (
            self.prep_status_enable and not self._check_remote_file_exists(
                f"{self.resources}\\petclinic\\VerifyPetClinic.class"
            )
        ):
            logging.info("Preparing for first use.")

            # Copy over resources to DUT
            logging.info(f"Uploading test files to {self.target}")
            self._upload(f"scenarios\\windows\\{self.module}\\{self.resources}", self.dut_exec_path)
            self._upload(r"utilities\open_source\petclinic", self.target)

            logging.info("Executing prep, this may take 10-15 minutes...")
            try:
                self._call(["pwsh", f'-NoProfile -File "{self.target}\\{self.module}_prep.ps1"'], fail_on_exception=False, timeout=3600)
            finally:
                self._copy_data_from_remote(self.result_dir)
            self.createPrepStatusControlFile(self.prep_version)

        # Call base class setUp() to dump config, call tool callbacks, and start measurment
        core.app_scenario.Scenario.setUp(self)


    def runTest(self):
        start_time = datetime.now().astimezone().isoformat()
        for i in range(int(self.loops)):
            logging.info(f"Running loop {i + 1}")
            self._call(["pwsh", f'-NoProfile -File "{self.target}\\{self.module}_run.ps1" -startTime {start_time}'], fail_on_exception=False)


    def tearDown(self):
        logging.info("Performing teardown.")
        # Call base class tearDown() to stop measurment, copy back data from DUT, and call tool callbacks
        core.app_scenario.Scenario.tearDown(self)


    def kill(self):
        try:
            logging.debug("Killing powershell shell")
            self._kill("pwsh.exe")
        except:
            pass

