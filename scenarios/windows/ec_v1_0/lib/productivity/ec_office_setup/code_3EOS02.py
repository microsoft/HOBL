# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

import logging
from core.parameters import Params
import os
import time

def run(scenario):
    logging.debug('Executing code block: code_3EOS02.py')

    # Get user profile folder
    if Params.get("global", "local_execution") == "0":
        userprofile = scenario._call(["cmd.exe", "/C echo %USERPROFILE%"])
    else:
        userprofile = os.environ['USERPROFILE']

    # prod_setup re-uploads abl_docs every iteration, so overwrite its small FamilyBudget.xlsx each time.
    workbook_source = os.path.join(os.path.dirname(__file__), "abl_docs", "FamilyBudget.xlsx")
    workbook_dest = os.path.join(userprofile, "OneDrive", "abl_docs")
    for i in range(12):
        try:
            scenario._upload(workbook_source, workbook_dest, check_modified=False)
            return
        except Exception as e:
            logging.error(f"Could not copy the large Excel workbook to OneDrive: {e}")
        time.sleep(10)
    scenario.fail("Could not copy the large Excel workbook to OneDrive in 12 tries.")
