# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

##
# OpenCV build workload
##

import logging
import core.app_scenario
from core.parameters import Params
from scenarios.common.opencv_resources.results import defaults, hobl_commit, measure, settings
from scenarios.common.opencv_resources.versions import prepared_group
from datetime import datetime

class OpencvBuild(core.app_scenario.Scenario):

    module = __module__.split('.')[-1]
    prep_version = "9"
    resources = module + "_resources"


    # Set default parameters
    defaults(Params, module, windows=True)


    def setUp(self):
        # Get parameters
        self.platform = Params.get('global', 'platform')
        self.config = settings(lambda key: Params.get(self.module, key), windows=True)
        self.revision = hobl_commit(Params.get(self.module, 'hobl_commit'))

        self.target = f"{self.dut_exec_path}\\{self.resources}"

        # Test if already set up
        if self.checkPrepStatus([self.module + self.prep_version]):
            logging.info("Preparing for first use.")

            # Copy over resources to DUT
            logging.info(f"Uploading test files to {self.target}")
            self._upload(f"scenarios\\windows\\{self.module}\\{self.resources}", self.dut_exec_path)
            for name in ('prepare.cmake', 'recipes.cmake', 'inventory.cmake'):
                self._upload(rf"scenarios\common\opencv_resources\{name}", self.target, check_modified=False)

            # Excute prep script
            logging.info("Executing prep, this make take 10-15 minutes...")
            try:
                self._call(["pwsh", f'-NoProfile -File "{self.target}\\{self.module}_prep.ps1"'])
            finally:
                self._copy_data_from_remote(self.result_dir)
            self.createPrepStatusControlFile(self.prep_version)

        c = self.config
        self.groups = {}
        for version in c['versions']:
            args = f"-OpenCVVersion {version} -BuildConfig {c['build_config']} -BuildTool {c['build_tool']} -Compiler {c['compiler']}"
            output = self._call(["pwsh", f'-NoProfile -File "{self.target}\\{self.module}_prep.ps1" {args}'])
            self.groups[version] = prepared_group(output)

        # Call base class setUp() to dump config, call tool callbacks, and start measurment
        core.app_scenario.Scenario.setUp(self)


    def runTest(self):
        start_time = datetime.now().astimezone().isoformat()

        def invoke(ref, group, phase, loop):
            args = (f"-OpenCVVersion {ref} -Commit {group['opencv_commit']} -Group {group['group']} "
                    f"-Phase {phase} -Loop {loop} -StartTime {start_time}")
            return self._call(["pwsh", f'-NoProfile -File "{self.target}\\{self.module}_run.ps1" {args}'],
                              timeout=3600, expected_exit_code="")

        measure(self.result_dir, self.module, self.testname, self.dut_ip, self.revision,
                self.config, self.groups, invoke)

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

