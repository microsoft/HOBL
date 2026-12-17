# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

from core.parameters import Params
from utilities.open_source.modules import import_run_user_only

def run():
    Params.setCalculated('scenario_section', __package__.split('.')[-1])
    run_user_only()
    Params.setParam('zoom', 'bot_count', '4')
    return

def run_user_only():
    import_run_user_only('scenarios\\windows\\consr_mt_v1_0\\lib\\productivity\\zoom_add_bots')
    import_run_user_only('scenarios\\windows\\consr_mt_v1_0\\lib\\productivity\\zoom_join_meeting')
    import_run_user_only('scenarios\\windows\\consr_mt_v1_0\\lib\\productivity\\zoom_leave_meeting')
    import_run_user_only('scenarios\\windows\\consr_mt_v1_0\\lib\\productivity\\zoom_remove_bots')
    import_run_user_only('scenarios\\windows\\consr_mt_v1_0\\lib\\productivity\\zoom_switch_to')
    return
