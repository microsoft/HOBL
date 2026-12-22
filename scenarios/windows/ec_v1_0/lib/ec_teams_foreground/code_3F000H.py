# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

import logging
import time
from core.parameters import Params


def run(scenario):
    until = float(Params.get("ec_v1_0", "teams_fg_until"))
    run_start = scenario.daq_start_time or scenario.scenario_start_time
    wait = until - (time.time() - run_start)
    if wait > 0:
        logging.info(f"Keeping Teams in the foreground for {wait:.1f} s")
        time.sleep(wait)
    scenario._sleep_to_now()
