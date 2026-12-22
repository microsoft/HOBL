# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

##
# OpenCV build workload
##

import logging
import core.app_scenario
from core.parameters import Params
from scenarios.common.opencv_resources.deployment import capture_generated, prepare_groups, stage_resources
from scenarios.common.opencv_resources.results import defaults, hobl_version, measure, settings
from scenarios.common.opencv_resources.parts_study import collect_parts, prepared_parts_python
from scenarios.common.opencv_resources.retention import cleanup_after_pass, register_tree
from datetime import datetime

class OpencvBuild(core.app_scenario.Scenario):

    module = __module__.split('.')[-1]
    prep_version = "10"
    resources = module + "_resources"
    after_pass = cleanup_after_pass


    # Set default parameters
    defaults(Params, module, windows=True)


    def setUp(self):
        # Get parameters
        self.platform = Params.get('global', 'platform')
        self.config = settings(lambda key: Params.get(self.module, key), windows=True)
        self.host_version = hobl_version()

        self.target = stage_resources(self, windows=True)

        placement = f"-WorkspaceVolume {self.config['workspace_volume']}"
        if self.checkPrepStatus([self.module + self.prep_version, 'opencv_build_vs2022.txt']):
            # Excute prep script
            logging.info("Executing prep, this make take 10-15 minutes...")
            try:
                self._call(["pwsh", f'-NoProfile -File "{self.target}\\{self.module}_prep.ps1" {placement}'])
            finally:
                self._copy_data_from_remote(self.result_dir)
            self.createPrepStatusControlFile(self.prep_version)

        c = self.config
        def configure(version, parts=False):
            args = f"-OpenCVVersion {version} -BuildConfig {c['build_config']} -BuildTool {c['build_tool']} -Compiler {c['compiler']}"
            if 'modules' in c:
                args += f' -Modules:"{c["modules"]}"'
            if 'cmake_defines' in c:
                args += f' -CMakeDefines:"{c["cmake_defines"]}"'
            if 'llvm_root' in c:
                args += f' -LlvmRoot "{c["llvm_root"]}"'
            if parts:
                args += f' -Parts -PartsPython "{self.parts_python}"'
            elif c.get('part_loops'):
                args += " -CheckPartsPython"
            output = self._call(["pwsh", f'-NoProfile -File "{self.target}\\{self.module}_prep.ps1" {args} {placement}'])
            if not parts and c.get('part_loops'):
                self.parts_python = prepared_parts_python(output)
            return register_tree(self, output)

        self.groups = prepare_groups(self, configure)
        self.configure_version = configure

        # Call base class setUp() to dump config, call tool callbacks, and start measurment
        core.app_scenario.Scenario.setUp(self)


    def runTest(self):
        start_time = datetime.now().astimezone().isoformat()

        def invoke(ref, group, phase, loop):
            args = (f"-OpenCVVersion {ref} -Commit {group['opencv_commit']} -Group {group['group']} "
                    f"-Phase {phase} -Loop {loop} -StartTime {start_time} "
                    f"-WorkspaceVolume {self.config['workspace_volume']}")
            if self.config.get('tuned_msbuild'):
                args += " -TunedMSBuild"
            if 'llvm_root' in self.config:
                args += f" -ExpectedClangHash {group['clang_cl_sha256']}"
            return self._call(["pwsh", f'-NoProfile -File "{self.target}\\{self.module}_run.ps1" {args}'],
                              timeout=7200 if phase == 'parts' and self.config['build_tool'] == 'msbuild' else 3600,
                              expected_exit_code="")

        self.all_loops_passed = measure(self.result_dir, self.module, self.testname, self.dut_ip, self.host_version,
                                        self.config, self.groups, invoke, lambda group: capture_generated(self, group))
        collect_parts(self, invoke)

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
