# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

from core.parameters import Params
from utilities.open_source.modules import import_run_user_only

def run():
    Params.setCalculated('scenario_section', __package__.split('.')[-1])
    run_user_only()
    Params.setDefault('outlook_classic_compose', 'attachment1', 'none', desc='File name in abl_docs to attach, or none', valOptions=[])
    Params.setDefault('outlook_classic_compose', 'attachment2', 'none', desc='Second file name in abl_docs to attach, or none', valOptions=[])
    Params.setDefault('outlook_classic_compose', 'event_tag', 'OutlookCompose', desc='ETW tag sent when composing starts', valOptions=[])
    return

def run_user_only():
    import_run_user_only('scenarios\\windows\\_library\\misc\\etw_event_tag')
    import_run_user_only('scenarios\\windows\\_library\\misc\\recording_phase_begin')
    import_run_user_only('scenarios\\windows\\_library\\misc\\recording_phase_end')
    import_run_user_only('scenarios\\windows\\_library\\productivity\\prod_outlook_switchto')
    return
