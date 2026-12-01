# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

##
# Fast API building Workload
##

import logging
import re
import core.app_scenario
from core.parameters import Params
from datetime import datetime

class SpringPetClinic(core.app_scenario.Scenario):

    module = __module__.split('.')[-1]
    prep_version = "8"
    resources = module + "_resources"


    # Set default parameters
    Params.setDefault(module, 'loops', '5')
    Params.setDefault(module, 'workspace_drive', '')


    def setUp(self):
        # Get parameters
        self.platform = Params.get('global', 'platform')
        self.loops = Params.get(self.module, 'loops')
        drive = Params.get(self.module, 'workspace_drive')
        if drive and not re.fullmatch(r'[A-Za-z]:?', drive):
            raise ValueError('workspace_drive must be a local drive letter, e.g. E')
        drive = drive[:1].upper()
        self.drive_arg = f' -workspaceDrive {drive}' if drive else ''
        prep_suffix = self.prep_version + (f'-volume-{drive}' if drive else '')

        self.target = f"{self.dut_exec_path}\\{self.resources}"

        # Test if already set up
        if self.checkPrepStatus([self.module + prep_suffix]):
            logging.info("Preparing for first use.")

            # Copy over resources to DUT
            logging.info(f"Uploading test files to {self.target}")
            self._upload(f"scenarios\\windows\\{self.module}\\{self.resources}", self.dut_exec_path)

            # Excute prep script
            logging.info("Executing prep, this make take 10-15 minutes...")
            try:
                self._call(["pwsh", f"{self.target}\\{self.module}_prep.ps1{self.drive_arg}"], timeout=3600)
            finally:
                self._copy_data_from_remote(self.result_dir)
            self.createPrepStatusControlFile(prep_suffix)

        # Call base class setUp() to dump config, call tool callbacks, and start measurment
        core.app_scenario.Scenario.setUp(self)


    def runTest(self):
        start_time = datetime.now().astimezone().isoformat()
        for i in range(int(self.loops)):
            logging.info(f"Running loop {i + 1}")
            self._call(["pwsh", f"{self.target}\\{self.module}_run.ps1 -startTime {start_time}{self.drive_arg}"])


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

