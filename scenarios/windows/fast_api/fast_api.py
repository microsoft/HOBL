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

class FastApi(core.app_scenario.Scenario):

    module = __module__.split('.')[-1]
    prep_version = "11"
    resources = module + "_resources"


    # Set default parameters
    Params.setDefault(module, 'loops', '5')
    Params.setDefault(module, 'workers', 'auto')
    Params.setDefault(module, 'workload_drive', '', desc="Optional DUT drive letter (e.g. E:) or 'devdrive' to require the DUT's only fixed, lettered Windows Dev Drive.")


    def setUp(self):
        # Get parameters
        self.platform = Params.get('global', 'platform')
        self.loops = Params.get(self.module, 'loops')
        self.workers = Params.get(self.module, 'workers')
        if not re.fullmatch(r'auto|[0-9]+', self.workers):
            raise ValueError(f"{self.module}:workers must be 'auto' or a non-negative integer.")

        self.target = f"{self.dut_exec_path}\\{self.resources}"
        source = os.path.join("scenarios", "windows", self.module, self.resources)
        drive = Params.get(self.module, 'workload_drive').strip()
        require_dev_drive = drive.lower() == 'devdrive'
        prep_suffix = self.prep_version
        volume_receipt = None
        self.drive_arg = ""
        prep_arg = ""
        if drive:
            if require_dev_drive:
                probe = "fast_api_dev_drive.ps1"
                self._remote_make_dir(self.target)
                self._upload(os.path.join(source, probe), self.target, check_modified=False)
                found = self._call(["pwsh", f'-NoProfile -NonInteractive -File "{self.target}\\{probe}"']).strip().splitlines()
                if len(found) != 1:
                    letters = ", ".join(line.partition(" ")[0] for line in found) or "none"
                    raise RuntimeError(f"{self.module}:workload_drive=devdrive requires exactly one fixed, lettered "
                                       f"Windows Dev Drive on the DUT; found {letters}. No drive was selected.")
                identity = found[0]
            elif re.fullmatch(r'[A-Za-z]:', drive):
                mount = self._call(["mountvol.exe", f"{drive.upper()}\\ /L"]).strip()
                identity = f"{drive} {mount}"
            else:
                raise ValueError(f"{self.module}:workload_drive must be 'devdrive' or a DUT drive letter such as 'E:'.")
            match = re.fullmatch(r'([a-z]:) \\\\\?\\Volume\{([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\}\\', identity, re.I | re.ASCII)
            if not match:
                raise RuntimeError(f"Cannot identify the FastAPI workload volume for {drive}: {identity!r}")
            drive, volume_id = match[1].upper(), match[2].lower()
            prep_suffix += f"_drive_v2_{drive[0]}_{volume_id}"
            self.drive_arg = f" -WorkloadDrive {drive} -ExpectedVolumeId {volume_id}"
            if require_dev_drive:
                self.drive_arg += " -RequireDevDrive"
                logging.info("FastAPI selected Windows Dev Drive %s (%s) on the DUT", drive, volume_id)
            receipt_name = f"{self.module}{prep_suffix}.ready"
            volume_receipt = fr"{drive}\hobl_workloads\fast_api\.venv\{receipt_name}"
            prep_arg = f" -PrepReceipt {receipt_name}"

        logging.info("FastAPI prep marker: %s%s", self.module, prep_suffix)
        needs_prep = self.checkPrepStatus([self.module + prep_suffix])
        if volume_receipt and not needs_prep and self.prep_status_enable:
            needs_prep = not self._check_remote_file_exists(volume_receipt, in_exec_path=False)

        # A directory upload would delete the default .venv when preparing another drive.
        files = ["fast_api_workload.ps1", f"{self.module}_run.ps1"]
        if drive:
            files.append("fast_api_runtime.py")
        if needs_prep:
            if not require_dev_drive:
                self._remote_make_dir(self.target)
            files.extend([f"{self.module}_prep.ps1", ".vsconfig_arm64", ".vsconfig_x64"])
        for name in files:
            self._upload(os.path.join(source, name), self.target, check_modified=False)

        if needs_prep:
            logging.info("Executing FastAPI prep; this may take 10-15 minutes...")
            try:
                self._call(["pwsh", f"{self.target}\\{self.module}_prep.ps1{self.drive_arg}{prep_arg}"])
            finally:
                self._copy_data_from_remote(self.result_dir)
            if volume_receipt and not self._check_remote_file_exists(volume_receipt, in_exec_path=False):
                raise RuntimeError(f"FastAPI prep did not leave its success marker at {volume_receipt}.")
            self.createPrepStatusControlFile(prep_suffix)

        # Call base class setUp() to dump config, call tool callbacks, and start measurment
        core.app_scenario.Scenario.setUp(self)


    def runTest(self):
        start_time = datetime.now().astimezone().isoformat()
        for i in range(int(self.loops)):
            logging.info(f"Running loop {i + 1}")
            self._call(["pwsh", f"{self.target}\\{self.module}_run.ps1 -startTime {start_time} -Workers {self.workers}{self.drive_arg}"], timeout = 3600)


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

