# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

import logging
import time
import os

def run(scenario):
    logging.debug('Executing code block: code_11LAK6C.py')

    # Define paths
    mac_cli = os.path.join("downloads", "benchmark-launcher-cli")

    # Download the zip file if not already present
    scenario._check_and_download('benchmark-launcher-cli-mac.zip', "downloads", url='https://download.blender.org/release/BlenderBenchmark2.0/launcher/benchmark-launcher-cli-3.1.0-macos.zip')
    
    scenario._upload(mac_cli, "/Users/Shared/hobl_bin/", check_modified=True)
    
    logging.info("Removing quarantine attribute from benchmark-launcher-cli")
    try:
        scenario._call(["xattr", "-d com.apple.quarantine /Users/Shared/hobl_bin/benchmark-launcher-cli"])
    except:
        pass
    
    logging.info("Checking/Downloading Benchmark Version")
    scenario._call(["/Users/Shared/hobl_bin/benchmark-launcher-cli", "blender download 4.4.0"])

    logging.info("Checking/Downloading Benchmark Scenes")
    scenario._call(["/Users/Shared/hobl_bin/benchmark-launcher-cli", " scenes download --blender-version 4.4.0 monster junkshop classroom"])

