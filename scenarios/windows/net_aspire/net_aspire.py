# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

##
# .NET Apire Compiling Workload
##

import logging
import os
import core.app_scenario
from core.parameters import Params
from datetime import datetime

class NetAspire(core.app_scenario.Scenario):

    module = __module__.split('.')[-1]
    prep_version = "10"
    resources = module + "_resources"


    # Set default parameters
    Params.setDefault(module, 'loops', '4')
    Params.setDefault(module, 'binlog', '0', desc="Collect an MSBuild binary log for each build (adds overhead).", valOptions=['0', '1'])
    Params.setDefault(module, 'roslyn_variant', 'A',
                      desc="A: stock SDK; B: replace only VBCSCompiler.dll; C: isolated Roslyn main toolset.",
                      valOptions=['A', 'B', 'C'])

    def _recover_roslyn(self):
        if self._check_remote_file_exists("net_aspire_roslyn.pending"):
            self._call(["pwsh", f"{self.target}\\net_aspire_roslyn.ps1 -Variant Recover"])


    def setUp(self):
        # Get parameters
        self.platform = Params.get('global', 'platform')
        self.loops = Params.get(self.module, 'loops')
        self.binlog = Params.get(self.module, 'binlog') == '1'
        self.roslyn = Params.get(self.module, 'roslyn_variant')
        payloads = {'A': None, 'B': 'VBCSCompiler.dll', 'C': 'roslyn-main.zip'}
        if self.roslyn not in payloads:
            self.fail("net_aspire:roslyn_variant must be A, B or C")

        self.target = f"{self.dut_exec_path}\\{self.resources}"

        # Upload resources on every run, not only before prep. Prep is skipped when its marker
        # already exists on the DUT, which would leave the run/teardown scripts from whichever
        # branch uploaded last.
        logging.info(f"Uploading test files to {self.target}")
        self._upload(f"scenarios\\windows\\{self.module}\\{self.resources}", self.dut_exec_path)
        self._recover_roslyn()
        if payloads[self.roslyn]:
            payload = self.resolve(os.path.join('downloads', self.module, payloads[self.roslyn]))
            self._upload(str(payload), self.target, check_modified=False)

        # Test if already set up
        if self.checkPrepStatus([self.module + self.prep_version]):
            logging.info("Preparing for first use.")

            # Excute prep script
            logging.info("Executing prep, this make take 10-15 minutes...")
            try:
                self._call(["pwsh", f"{self.target}\\{self.module}_prep.ps1"])
            finally:
                self._copy_data_from_remote(self.result_dir)
            self.createPrepStatusControlFile(self.prep_version)

        # Call base class setUp() to dump config, call tool callbacks, and start measurment
        core.app_scenario.Scenario.setUp(self)


    def runTest(self):
        start_time = datetime.now().astimezone().isoformat()
        run_args = " -binlog" if self.binlog else ""
        if self.roslyn != 'A':
            loops = int(self.loops)
            logging.info("Running Roslyn variant %s, %d builds", self.roslyn, loops)
            self._call(["pwsh", f"{self.target}\\net_aspire_roslyn.ps1 -Variant {self.roslyn} "
                               f"-Loops {loops} -StartTime {start_time}{run_args}"],
                       timeout=1800 * loops)
            return
        for i in range(int(self.loops)):
            logging.info(f"Running loop {i + 1}")
            self._call(["pwsh", f"{self.target}\\{self.module}_run.ps1 -startTime {start_time}{run_args}"])


    def tearDown(self):
        logging.info("Performing teardown.")
        if self.roslyn == 'B':
            self._recover_roslyn()
        # Call base class tearDown() to stop measurment, copy back data from DUT, and call tool callbacks
        core.app_scenario.Scenario.tearDown(self)

        logging.info("Executing teardown script.")
        self._call(["pwsh", f"{self.target}\\{self.module}_teardown.ps1"])


    def kill(self):
        try:
            logging.debug("Killing command shell")
            self._kill("cmd.exe")
        except:
            pass

