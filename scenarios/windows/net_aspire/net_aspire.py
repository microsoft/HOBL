# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

##
# .NET Apire Compiling Workload
##

import logging
import ntpath
import os
import re
import core.app_scenario
from core.parameters import Params
from datetime import datetime

class NetAspire(core.app_scenario.Scenario):

    module = __module__.split('.')[-1]
    prep_version = "20"
    resources = module + "_resources"


    # Set default parameters
    Params.setDefault(module, 'loops', '4')
    Params.setDefault(module, 'workload_drive', '', desc="Optional DUT drive for the Aspire checkout, NuGet caches and TEMP (e.g. E:). Default: the HOBL script drive.")
    Params.setDefault(module, 'binlog', '0', desc="Collect an MSBuild binary log for each build (adds overhead).", valOptions=['0', '1'])
    Params.setDefault(module, 'defender_exclusion', '0', desc="Experiment: temporarily exclude the Aspire checkout, NuGet cache and dotnet install from Microsoft Defender during each run (requires admin; removed afterwards). 2 = also exclude the build processes (dotnet, MSBuild, VBCSCompiler, csc).", valOptions=['0', '1', '2'])
    Params.setDefault(module, 'playwright_browsers', '0', desc="Install Playwright browsers during each timed build in the same four test projects as the Aspire v17.0.0 local Windows default (0 = skip, as in microsoft/aspire#22815).", valOptions=['0', '1'])
    Params.setDefault(module, 'protobuf_tools_cpu', 'default', desc="Select protoc and gRPC plugin tools: default uses Grpc.Tools auto-selection, x86/x64 use bundled tools, and arm64 uses separately staged native tools.", valOptions=['default', 'x86', 'x64', 'arm64'])


    def setUp(self):
        # Get parameters
        self.platform = Params.get('global', 'platform')
        self.loops = Params.get(self.module, 'loops')
        self.binlog = Params.get(self.module, 'binlog') == '1'
        self.defender_exclusion = Params.get(self.module, 'defender_exclusion').strip()
        if self.defender_exclusion not in ('0', '1', '2'):
            raise ValueError(f"{self.module}:defender_exclusion must be 0, 1 or 2, got {self.defender_exclusion!r}.")
        self.playwright_browsers = Params.get(self.module, 'playwright_browsers') == '1'
        self.protobuf_tools_cpu = Params.get(self.module, 'protobuf_tools_cpu')
        if self.protobuf_tools_cpu not in ('default', 'x86', 'x64', 'arm64'):
            raise ValueError(f"{self.module}:protobuf_tools_cpu must be default, x86, x64, or arm64, got {self.protobuf_tools_cpu!r}.")
        drive = Params.get(self.module, 'workload_drive').strip()
        if drive:
            match = re.fullmatch(r'([A-Za-z]):?\\?', drive)
            if not match:
                raise ValueError(f"{self.module}:workload_drive must be a DUT drive letter such as 'E:', got {drive!r}.")
            drive = match[1].upper() + ":"
            if drive == ntpath.splitdrive(self.dut_exec_path)[0].upper():
                drive = ""
        self.drive_arg = f" -WorkloadDrive {drive}" if drive else ""
        prep_suffix = self.prep_version + (f"_{drive[0]}" if drive else "")

        self.target = f"{self.dut_exec_path}\\{self.resources}"

        # Always upload resources so run/teardown scripts match this checkout even when
        # prep is skipped (e.g. switching between branches that use different prep_versions).
        logging.info(f"Uploading test files to {self.target}")
        self._upload(f"scenarios\\windows\\{self.module}\\{self.resources}", self.dut_exec_path)

        # Test if already set up
        if self.checkPrepStatus([self.module + prep_suffix]):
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
        run_args = self.drive_arg + (" -binlog" if self.binlog else "")
        if self.defender_exclusion != '0':
            run_args += " -defenderExclusion"
        if self.defender_exclusion == '2':
            run_args += " -defenderProcessExclusion"
        if self.playwright_browsers:
            run_args += " -playwrightBrowsers"
        if self.protobuf_tools_cpu != 'default':
            run_args += f" -protobufToolsCpu {self.protobuf_tools_cpu}"
        for i in range(int(self.loops)):
            logging.info(f"Running loop {i + 1}")
            self._call(["pwsh", f"{self.target}\\{self.module}_run.ps1 -startTime {start_time}{run_args}"])


    def tearDown(self):
        logging.info("Performing teardown.")
        # Call base class tearDown() to stop measurment, copy back data from DUT, and call tool callbacks
        core.app_scenario.Scenario.tearDown(self)

        logging.info("Executing teardown script.")
        self._call(["pwsh", f"{self.target}\\{self.module}_teardown.ps1{self.drive_arg}"])


    def kill(self):
        try:
            logging.debug("Killing command shell")
            self._kill("cmd.exe")
        except:
            pass

