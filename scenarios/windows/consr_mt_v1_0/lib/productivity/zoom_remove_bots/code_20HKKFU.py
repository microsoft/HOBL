# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

"""Stop only this DUT's Zoom bot project on the HOBL host.

Uses global:dut_name directly, matching zoom_add_bots. Requires the complete
utilities\\proprietary\\ZoomBots bundle and Docker on the host. Does not require
meeting credentials; launcher failures and timeouts fail the action.
"""

import logging
from pathlib import Path

from core.parameters import Params


def run(scenario):
    logging.debug('Executing code block: code_20HKKFU.py')
    project_name = Params.get('global', 'dut_name')
    script = Path(__file__).resolve().parents[6] / 'utilities' / 'proprietary' / 'ZoomBots' / 'stop-bots.ps1'
    if not script.is_file():
        raise FileNotFoundError(f'Zoom bot stop script not found on the HOBL host: {script}')

    logging.info('Stopping Zoom bots on the HOBL host for project %s using %s', project_name, script)
    # Compose writes normal progress to stderr; keep it out of HOBL's error log.
    scenario._host_call(
        'powershell.exe -NoProfile -NonInteractive -OutputFormat Text -ExecutionPolicy Bypass '
        f'-File "{script}" -ProjectName "{project_name}" 2>&1',
        cwd=str(script.parent),
        expected_exit_code='0',
        blocking=True,
        timeout=1800,
        output=True,
    )
    logging.info('Stopped and removed Zoom bot containers for project %s', project_name)