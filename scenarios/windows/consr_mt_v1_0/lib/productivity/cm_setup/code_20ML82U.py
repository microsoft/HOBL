# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

import logging
import os

from core.parameters import Params

def run(scenario):
    logging.debug('Executing code block: code_20ML82U.py')

    doc_source = os.path.normpath(os.path.join(
        os.path.dirname(__file__), "..", "..", "..", "..",
        "_library", "productivity", "prod_setup", "abl_docs", "BigFamilyBudget.xlsx"
    ))

    if Params.get("global", "local_execution") == "0":
        userprofile = scenario._call(["cmd.exe", "/C echo %USERPROFILE%"]).strip()
    else:
        userprofile = os.environ["USERPROFILE"]

    doc_dest = os.path.join(userprofile, "OneDrive", "abl_docs")
    scenario._call(
        ["cmd.exe", f'/C if not exist "{doc_dest}" mkdir "{doc_dest}"'],
        expected_exit_code="0", fail_on_exception=True,
    )
    logging.info(f"Uploading {doc_source} to {doc_dest} as FamilyBudget.xlsx")
    scenario._upload(doc_source, doc_dest, check_modified=False)
    scenario._call(
        ["cmd.exe", f'/C move /Y "{os.path.join(doc_dest, "BigFamilyBudget.xlsx")}" '
                    f'"{os.path.join(doc_dest, "FamilyBudget.xlsx")}"'],
        expected_exit_code="0", fail_on_exception=True,
    )
    scenario._sleep_to_now()