# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

import logging
import time
from core.parameters import Params

# This check runs only at web tab boundaries. If teams:duration falls shortly after a
# boundary, wait for it instead of ending the call a whole tab (60-120 s) late.
MAX_WAIT_S = 30


def run(scenario):
    Params.setParam("ec_v1_0", "teams_end_call_now", "0")
    if Params.get("ec_v1_0", "background_teams") != "1":
        return
    if Params.get("ec_v1_0", "teams_call_ended") == "1":
        return

    duration = float(Params.get("teams", "duration"))
    run_start = scenario.daq_start_time or scenario.scenario_start_time
    remaining = duration - (time.time() - run_start)
    if remaining > MAX_WAIT_S:
        logging.info(f"Teams call continues: {remaining:.1f} s until teams:duration ({duration:.0f} s)")
        return
    if remaining > 0:
        logging.info(f"Waiting {remaining:.1f} s to end the Teams call at teams:duration ({duration:.0f} s)")
        time.sleep(remaining)
        scenario._sleep_to_now()

    logging.info(f"Ending the Teams call {time.time() - run_start:.1f} s into the run (teams:duration {duration:.0f} s)")
    Params.setParam("ec_v1_0", "teams_end_call_now", "1")
