# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

##
# Fast API building Workload
##

import logging
import os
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
    Params.setDefault(module, 'workload_drive', '', desc="Optional DUT drive letter (e.g. E:) or 'devdrive'.")

    def _resolve_workload_drive(self):
        drive = Params.get(self.module, 'workload_drive').strip()
        if not drive:
            return ""
        if drive.lower() == 'devdrive':
            found = self._call(["pwsh", f'-NoProfile -NonInteractive -File "{self.target}\\spring_petclinic_workload.ps1" -DiscoverDevDrive']).strip().splitlines()
            if len(found) != 1 or not re.fullmatch(r'[A-Z]:', found[0]):
                raise RuntimeError(f"{self.module}:workload_drive=devdrive requires one trusted Dev Drive on the DUT; found {', '.join(found) or 'none'}.")
            logging.info("PetClinic selected Windows Dev Drive %s", found[0])
            return found[0]
        if re.fullmatch(r'[A-Za-z]:', drive):
            return drive.upper()
        raise ValueError(f"{self.module}:workload_drive must be 'devdrive' or a drive letter such as 'E:'.")


    def setUp(self):
        # Get parameters
        self.platform = Params.get('global', 'platform')
        self.loops = Params.get(self.module, 'loops')

        self.target = f"{self.dut_exec_path}\\{self.resources}"
        source = os.path.join("scenarios", "windows", self.module, self.resources)
        self._remote_make_dir(self.target)
        for name in ("spring_petclinic_workload.ps1", f"{self.module}_run.ps1"):
            self._upload(os.path.join(source, name), self.target, check_modified=False)

        drive = self._resolve_workload_drive()
        self.drive_arg = f" -WorkloadDrive {drive}" if drive else ""
        prep_suffix = f"{self.prep_version}_drive_{drive[0]}" if drive else self.prep_version
        needs_prep = bool(self.checkPrepStatus([self.module + prep_suffix]))
        if drive and not needs_prep and self.prep_status_enable:
            needs_prep = not self._check_remote_file_exists(
                fr"{drive}\hobl_workloads\spring_petclinic\jdk\bin\java.exe", in_exec_path=False
            )
        if needs_prep:
            logging.info("Preparing for first use.")
            self._upload(os.path.join(source, f"{self.module}_prep.ps1"), self.target, check_modified=False)

            # Excute prep script
            logging.info("Executing prep, this make take 10-15 minutes...")
            try:
                self._call(["pwsh", f"{self.target}\\{self.module}_prep.ps1{self.drive_arg}"], fail_on_exception=False, timeout=3600)
            finally:
                self._copy_data_from_remote(self.result_dir)
            self.createPrepStatusControlFile(prep_suffix)

        # Call base class setUp() to dump config, call tool callbacks, and start measurment
        core.app_scenario.Scenario.setUp(self)


    def runTest(self):
        start_time = datetime.now().astimezone().isoformat()
        for i in range(int(self.loops)):
            logging.info(f"Running loop {i + 1}")
            self._call(["pwsh", f"{self.target}\\{self.module}_run.ps1 -startTime {start_time}{self.drive_arg}"], fail_on_exception=False)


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

