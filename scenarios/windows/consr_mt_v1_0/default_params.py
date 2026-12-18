# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

from core.parameters import Params
from utilities.open_source.modules import import_run_user_only

def run():
    Params.setCalculated('scenario_section', __package__.split('.')[-1])
    run_user_only()
    Params.setDefault('consr_mt_v1_0', 'background_teams', '1', desc='', valOptions=['0', '1'])
    Params.setDefault('consr_mt_v1_0', 'background_timers', '1', desc='', valOptions=['0', '1'])
    Params.setDefault('consr_mt_v1_0', 'powershell_download', '1', desc='', valOptions=['0', '1'])
    Params.setParam(None, 'web_replay_run', '1')
    Params.setParam(None, 'phase_reporting', '1')
    Params.setDefault('consr_mt_v1_0', 'perf_run', '0', desc='', valOptions=['0', '1'])
    Params.setDefault('consr_mt_v1_0', 'large_file_operations', '1', desc='Create and zip large file for disk activity', valOptions=['0', '1'])
    Params.setParam('teams', 'collect_MSTeams_Logs', '0')
    return

def run_user_only():
    import_run_user_only('scenarios\\windows\\_library\\Teams\\teams_collect_logs')
    import_run_user_only('scenarios\\windows\\_library\\Teams\\teams_end_call')
    import_run_user_only('scenarios\\windows\\_library\\Teams\\teams_setup')
    import_run_user_only('scenarios\\windows\\_library\\enterprise_collab\\perf_setup')
    import_run_user_only('scenarios\\windows\\_library\\enterprise_collab\\timers_setup')
    import_run_user_only('scenarios\\windows\\_library\\enterprise_collab\\timers_teardown')
    import_run_user_only('scenarios\\windows\\_library\\productivity\\prod_kill')
    import_run_user_only('scenarios\\windows\\_library\\productivity\\prod_setup')
    import_run_user_only('scenarios\\windows\\_library\\web\\web_check')
    import_run_user_only('scenarios\\windows\\_library\\web\\web_close_tabs')
    import_run_user_only('scenarios\\windows\\_library\\web\\web_kill')
    import_run_user_only('scenarios\\windows\\_library\\web\\web_setup')
    import_run_user_only('scenarios\\windows\\_library\\web\\web_switchto')
    import_run_user_only('scenarios\\windows\\consr_mt_v1_0\\lib\\cm_run')
    import_run_user_only('scenarios\\windows\\consr_mt_v1_0\\lib\\misc\\taskmanager_setup')
    Params.setUserDefault('teams', 'send_screen', '0', desc='', valOptions=['0', '1'], multiple=True)
    import_run_user_only('scenarios\\windows\\consr_mt_v1_0\\lib\\productivity\\cm_setup')
    return
