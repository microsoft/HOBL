# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

##
# Ollama building Workload
##

import logging
import core.app_scenario
from core.parameters import Params
from datetime import datetime
from pathlib import Path

class OpencvBuild(core.app_scenario.Scenario):

    module = __module__.split('.')[-1]
    prep_version = "7"
    resources = module + "_resources"


    # Set default parameters
    Params.setDefault(module, 'loops', '1')

    def _select_workspace(self):
        labels = {'cv_ms_ntfs': ('opencv_build', 'NTFS'), 'cv_ms_refs': ('opencv_build', 'ReFS'),
                  'cv_nj_ntfs': ('opencv_build_ninja', 'NTFS'), 'cv_nj_refs': ('opencv_build_ninja', 'ReFS')}
        name = Params.get('global', 'module_name').strip().lower()
        if name not in labels:
            if name.startswith(('cv_ms_', 'cv_nj_')):
                raise ValueError(f'Unknown OpenCV placement: {name}')
            return ''
        module, filesystem = labels[name]
        if self.module != module:
            raise ValueError(f'{name} requires scenario {module}, not {self.module}.')
        return filesystem


    def setUp(self):
        # Get parameters
        self.platform = Params.get('global', 'platform')
        self.loops = Params.get(self.module, 'loops')

        filesystem = self._select_workspace()
        self.workspace_args = f" -WorkspaceFileSystem {filesystem}" if filesystem else ""
        upload_dir = self.dut_exec_path
        marker = self.prep_version
        if filesystem:
            # Isolate staged scripts as well as CMake trees and markers from other rows and old deployments.
            upload_dir += f"\\opencv_placement_{filesystem.lower()}"
            marker += f"_placement1_{filesystem.lower()}"
        self.target = f"{upload_dir}\\{self.resources}"

        if filesystem:
            auditor = Path(__file__).resolve().parents[1] / 'opencv_build_ninja' / 'Get-OpenCvWorkspaceVolume.ps1'
            audit_script = f"{self.target}\\{auditor.name}"
            ready = (self._check_remote_file_exists(f"prep_status\\{self.module}{marker}") and
                     self._check_remote_file_exists(audit_script, in_exec_path=False))
            if ready:
                # The build cache can outlive the host revision of its read-only workspace check.
                self._upload(str(auditor), self.target, check_modified=False)
                status = self._call(["pwsh", f'-NoProfile -File "{audit_script}" -Scenario {self.module} '
                                      f'-ExpectedFileSystem {filesystem} -CheckPrepared']).strip()
                if status not in ('ready', 'missing'):
                    raise ValueError(f'Unexpected OpenCV workspace readiness: {status!r}')
                ready = status == 'ready'
            needs_prep = not ready
        else:
            needs_prep = self.checkPrepStatus([self.module + marker])
        if needs_prep:
            logging.info("Preparing for first use.")

            # Copy over resources to DUT
            logging.info(f"Uploading test files to {self.target}")
            if filesystem:
                self._remote_make_dir(upload_dir)
            self._upload(f"scenarios\\windows\\{self.module}\\{self.resources}", upload_dir)
            if filesystem:
                self._upload(str(auditor), self.target, check_modified=False)

            # Excute prep script
            logging.info("Executing prep, this make take 10-15 minutes...")
            try:
                self._call(["pwsh", f"{self.target}\\{self.module}_prep.ps1{self.workspace_args}"])
            finally:
                self._copy_data_from_remote(self.result_dir)
            self.createPrepStatusControlFile(marker)

        # Call base class setUp() to dump config, call tool callbacks, and start measurment
        core.app_scenario.Scenario.setUp(self)


    def runTest(self):
        start_time = datetime.now().astimezone().isoformat()
        for i in range(int(self.loops)):
            logging.info(f"Running loop {i + 1}")
            self._call(["pwsh", f"{self.target}\\{self.module}_run.ps1 -startTime {start_time}{self.workspace_args}"], timeout = 3600)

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

