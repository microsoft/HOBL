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
    Params.setDefault(module, 'workers', '0')
    Params.setDefault(module, 'workload_drive', '', desc="Optional DUT drive letter (e.g. E:) or 'devdrive'.")


    def _resolve_workload_drive(self):
        drive = Params.get(self.module, 'workload_drive').strip()
        if not drive:
            return ""
        if drive.lower() == 'devdrive':
            output = self._call(
                ["pwsh", f'-NoProfile -NonInteractive -File "{self.target}\\fast_api_workload.ps1" -DiscoverDevDrive']
            ).strip()
            lines = [line.strip() for line in output.splitlines() if line.strip()]
            found = [line.removeprefix('DEVDRIVE:').strip() for line in lines if line.startswith('DEVDRIVE:')]
            if len(found) != 1 or not re.fullmatch(r'[A-Z]:', found[0]):
                details = '; '.join(lines) if lines else 'no lettered volumes found'
                raise RuntimeError(
                    f"{self.module}:workload_drive=devdrive requires one trusted Dev Drive on the DUT; "
                    f"found {', '.join(found) or 'none'} ({details})."
                )
            logging.info("FastAPI selected Windows Dev Drive %s", found[0])
            return found[0]
        match = re.fullmatch(r'([A-Za-z])(?::[\\/]?)?', drive)
        if match:
            return match.group(1).upper() + ':'
        raise ValueError(f"{self.module}:workload_drive must be 'devdrive' or a drive letter such as 'E:'.")


    def setUp(self):
        # Get parameters
        self.platform = Params.get('global', 'platform')
        self.loops = Params.get(self.module, 'loops')
        self.workers = Params.get(self.module, 'workers')
        if not re.fullmatch(r'auto|[0-9]+', self.workers):
            raise ValueError(f"{self.module}:workers must be 'auto' or a non-negative integer.")

        self.target = f"{self.dut_exec_path}\\{self.resources}"
        source = os.path.join("scenarios", "windows", self.module, self.resources)

        # Upload every resource file except .venv so we never delete the default .venv in self.target.
        self._remote_make_dir(self.target)
        for name in sorted(os.listdir(source)):
            src_path = os.path.join(source, name)
            if name != ".venv" and os.path.isfile(src_path):
                self._upload(src_path, self.target, check_modified=False)

        drive = self._resolve_workload_drive()
        self.drive_arg = f" -WorkloadDrive {drive}" if drive else ""
        require_devdrive = Params.get(self.module, 'workload_drive').strip().lower() == 'devdrive'
        self.run_drive_arg = f"{self.drive_arg} -RequireDevDrive" if require_devdrive else self.drive_arg
        prep_suffix = f"{self.prep_version}_drive_{drive[0]}" if drive else self.prep_version
        self.prep_marker = self.module + prep_suffix
        logging.info("FastAPI prep marker: %s", self.prep_marker)

        needs_prep = bool(self.checkPrepStatus([self.prep_marker]))
        if drive and not needs_prep and self.prep_status_enable:
            check_out = self._call(
                ["pwsh", f'-NoProfile -NonInteractive -File "{self.target}\\fast_api_workload.ps1"{self.drive_arg} -CheckPrepared']
            ).strip()
            if not any(line.strip() == "PREPARED: READY" for line in check_out.splitlines()):
                logging.info("FastAPI workload drive %s requires re-prep (%s).", drive, check_out or "unknown state")
                needs_prep = True

        if needs_prep:
            logging.info("Preparing for first use.")

            # Excute prep script
            logging.info("Executing prep, this make take 10-15 minutes...")
            try:
                self._call(["pwsh", f"{self.target}\\{self.module}_prep.ps1{self.drive_arg}"])
            finally:
                self._copy_data_from_remote(self.result_dir)
            self.createPrepStatusControlFile(prep_suffix)

        # Call base class setUp() to dump config, call tool callbacks, and start measurment
        core.app_scenario.Scenario.setUp(self)


    def runTest(self):
        start_time = datetime.now().astimezone().isoformat()
        for i in range(int(self.loops)):
            logging.info(f"Running loop {i + 1}")
            self._call(["pwsh", f"{self.target}\\{self.module}_run.ps1 -startTime {start_time} -Workers {self.workers}{self.run_drive_arg} -PrepMarker {self.prep_marker}"], timeout = 3600)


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

