# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

import logging
import os

from core.parameters import Params

def run(scenario):
    logging.debug('Executing code block: code_20UME26.py')
    hobl_root = Params.get("global", "hobl_path", log=False) or r"C:\hobl"
    source = os.path.join(
        hobl_root, "scenarios", "windows", "consr_mt_v1_0", "assets",
        "Daniel Veesey - Sonata 8.mp3",
    )
    if not os.path.isfile(source):
        raise FileNotFoundError(f"Media file not found: {source}")

    logging.info(f"Uploading {source} to {scenario.dut_exec_path}")
    scenario._upload(source, scenario.dut_exec_path, check_modified=False)