# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

import logging
import time
from core.parameters import Params

# Runs at a web tab boundary, right after ec_teams_end_call decided the call continues.
# Teams stays in front until teams:duration and the call is ended from Teams. If the call
# has more than teams_foreground_max seconds left, Edge comes back after that many seconds
# and a later tab boundary ends the call.


def run(scenario):
    Params.setParam("ec_v1_0", "teams_fg_now", "0")
    if Params.get("ec_v1_0", "background_teams") != "1":
        return
    if Params.get("ec_v1_0", "teams_call_ended") == "1":
        logging.info("Teams foreground skipped: the Teams call already ended")
        return

    duration = float(Params.get("teams", "duration"))
    max_s = float(Params.get("ec_v1_0", "teams_foreground_max") or "180")
    run_start = scenario.daq_start_time or scenario.scenario_start_time
    elapsed = time.time() - run_start
    remaining = duration - elapsed
    if remaining <= 0:
        return

    end_call = remaining <= max_s
    until = duration if end_call else elapsed + max_s
    Params.setParam("ec_v1_0", "teams_fg_until", f"{until:.1f}")
    Params.setParam("ec_v1_0", "teams_fg_end_call", "1" if end_call else "0")
    Params.setParam("ec_v1_0", "teams_fg_now", "1")
    action = "end the call" if end_call else "return to Edge with the call still running"
    logging.info(f"Teams to the foreground at {elapsed:.1f} s until {until:.1f} s, then {action} (teams:duration {duration:.0f} s)")
