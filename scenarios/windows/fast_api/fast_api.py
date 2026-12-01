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
    Params.setDefault(module, 'workload_drive', '', desc="Optional DUT drive for the FastAPI checkout, base Python, venv, uv cache and temporary files (e.g. E:).")


    def setUp(self):
        # Get parameters
        self.platform = Params.get('global', 'platform')
        self.loops = Params.get(self.module, 'loops')
        self.workers = Params.get(self.module, 'workers')
        if not re.fullmatch(r'auto|[0-9]+', self.workers):
            raise ValueError(f"{self.module}:workers must be 'auto' or a non-negative integer.")

        drive = Params.get(self.module, 'workload_drive').strip()
        prep_suffix = self.prep_version
        volume_receipt = None
        self.drive_arg = ""
        prep_arg = ""
        if drive:
            if not re.fullmatch(r'[A-Za-z]:', drive):
                raise ValueError(f"{self.module}:workload_drive must be a DUT drive letter such as 'E:'.")
            drive = drive.upper()
            mount = self._call(["mountvol.exe", f"{drive}\\ /L"]).strip()
            match = re.fullmatch(r'\\\\\?\\Volume\{([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\}\\', mount, re.I)
            if not match:
                raise RuntimeError(f"Cannot identify the FastAPI workload volume mounted at {drive}: {mount!r}")
            volume_id = match[1].lower()
            prep_suffix += f"_drive_v2_{drive[0]}_{volume_id}"
            self.drive_arg = f" -WorkloadDrive {drive} -ExpectedVolumeId {volume_id}"
            receipt_name = f"{self.module}{prep_suffix}.ready"
            volume_receipt = fr"{drive}\hobl_workloads\fast_api\.venv\{receipt_name}"
            prep_arg = f" -PrepReceipt {receipt_name}"

        self.target = f"{self.dut_exec_path}\\{self.resources}"
        source = os.path.join("scenarios", "windows", self.module, self.resources)
        logging.info("FastAPI prep marker: %s%s", self.module, prep_suffix)
        needs_prep = self.checkPrepStatus([self.module + prep_suffix])
        if volume_receipt and not needs_prep and self.prep_status_enable:
            needs_prep = not self._check_remote_file_exists(volume_receipt, in_exec_path=False)

        # A directory upload would delete the default .venv when preparing another drive.
        files = ["fast_api_workload.ps1", f"{self.module}_run.ps1"]
        if drive:
            files.append("fast_api_runtime.py")
        if needs_prep:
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

