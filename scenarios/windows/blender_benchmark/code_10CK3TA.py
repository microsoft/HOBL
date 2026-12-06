# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

import logging
import os
import time

def run(scenario):
    logging.debug('Executing code block: code_10CK3TA.py')
    logging.debug('Checking if benchmark-launcher-cli.exe is already on the DUT')

    # Define paths
    exe_file = os.path.join("downloads", "benchmark-launcher-cli.exe")

    # Download the zip file if not already present
    scenario._check_and_download("benchmark-launcher-cli.exe", "downloads", url='https://download.blender.org/release/BlenderBenchmark2.0/launcher/benchmark-launcher-cli-3.3.0-windows.zip')
    
    scenario._upload(exe_file, scenario.dut_exec_path, check_modified=True)
    
    logging.info("Checking/Downloading Benchmark Version")
    scenario._call(["cmd.exe", "/C " + os.path.join(scenario.dut_exec_path, "benchmark-launcher-cli.exe") + " blender download 5.1.1"], expected_exit_code="")
    
    logging.info("Checking/Downloading Benchmark Scenes")
    scenario._call(["cmd.exe", "/C " + os.path.join(scenario.dut_exec_path, "benchmark-launcher-cli.exe") + " scenes download --blender-version 5.1.1 monster junkshop classroom"], expected_exit_code="")

