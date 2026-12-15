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
    Params.setDefault(module, 'workspace_filesystem', '')


    def setUp(self):
        # Get parameters
        self.platform = Params.get('global', 'platform')
        self.loops = Params.get(self.module, 'loops')
        drive = Params.get(self.module, 'workspace_drive').strip()
        filesystem = Params.get(self.module, 'workspace_filesystem').strip().upper()
        if filesystem not in ('', 'REFS', 'NTFS'):
            raise ValueError('workspace_filesystem must be empty, ReFS or NTFS')
        if filesystem and not drive:
            raise ValueError('workspace_filesystem requires workspace_drive')

        self.drive_arg = ''
        prep_suffix = self.prep_version
        receipt = None
        receipt_arg = ''
        if drive:
            if not re.fullmatch(r'[A-Za-z]:?', drive):
                raise ValueError('workspace_drive must be a local drive letter, e.g. E')
            drive = drive[:1].upper()
            identity = self._call(['pwsh', f'-NoProfile -Command "(Get-Volume -DriveLetter {drive} -ErrorAction Stop).Path"']).strip()
            match = re.fullmatch(r'\\\\\?\\Volume\{([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\}\\', identity, re.I)
            if not match:
                raise RuntimeError(f'Cannot identify PetClinic volume {drive}: {identity!r}')
            volume_id = match[1].lower()
            self.drive_arg = f' -workspaceDrive {drive} -expectedVolumeId {volume_id}'
            if filesystem:
                self.drive_arg += f' -expectedFileSystem {filesystem}'
            prep_suffix = f'{self.prep_version}-volume-{drive}-{volume_id}'
            receipt_name = f'{self.module}{prep_suffix}.ready'
            receipt = fr'{drive}:\hobl-petclinic-volume\{receipt_name}'
            receipt_arg = f' -prepReceipt {receipt_name}'

        self.target = f"{self.dut_exec_path}\\{self.resources}"

        # Test if already set up
        needs_prep = self.checkPrepStatus([self.module + prep_suffix]) or (
            receipt is not None and self.prep_status_enable and
            not self._check_remote_file_exists(receipt, in_exec_path=False)
        )
        if needs_prep:
            logging.info("Preparing for first use.")

            # Copy over resources to DUT
            logging.info(f"Uploading test files to {self.target}")
            self._upload(f"scenarios\\windows\\{self.module}\\{self.resources}", self.dut_exec_path)

            # Excute prep script
            logging.info("Executing prep, this make take 10-15 minutes...")
            try:
                # Passing CrashController tests print an expected Java exception.
                self._call(["pwsh", f"{self.target}\\{self.module}_prep.ps1{self.drive_arg}{receipt_arg}"],
                           fail_on_exception=False, expected_exit_code="0", timeout=3600)
            finally:
                self._copy_data_from_remote(self.result_dir)
            if receipt is not None and not self._check_remote_file_exists(receipt, in_exec_path=False):
                raise RuntimeError(f'Missing PetClinic prep receipt: {receipt}')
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

