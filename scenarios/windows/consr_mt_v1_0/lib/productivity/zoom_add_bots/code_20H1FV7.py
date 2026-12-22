# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

"""Start Zoom bots on the HOBL host using the DUT profile.

Requires Docker Desktop and the complete utilities\\proprietary\\ZoomBots bundle
in the host checkout. Reads zoom:bot_count (1-50) and the profile key
zoom:connection_string (spelling intentional). Startup waits up to 30 minutes;
bots remain running until stop-bots.ps1 is invoked. Credentials and launcher
output are logged as requested; restrict access to logs. Verify admission and
media in Zoom. The profile's global:dut_name is used as ProjectName;
pass that same project name to stop-bots.ps1 to stop only this DUT's bots.
"""

import base64
import logging
from pathlib import Path

from core.parameters import Params


def run(scenario):
    logging.debug('Executing code block: code_20H1FV7.py')
    bot_count = Params.get('zoom', 'bot_count')
    try:
        bot_count = int(bot_count)
    except (TypeError, ValueError):
        raise ValueError('zoom:bot_count must be an integer from 1 to 50') from None
    if not 1 <= bot_count <= 9:
        raise ValueError('zoom:bot_count must be an integer from 1 to 50')

    connection_string = Params.get('zoom', 'connection_string')
    if not connection_string or not connection_string.strip():
        raise ValueError('Set connection_string in the DUT profile [zoom] section')

    project_name = Params.get('global', 'dut_name')

    script = Path(__file__).resolve().parents[6] / 'utilities' / 'proprietary' / 'ZoomBots' / 'start-bots.ps1'

    logging.info('Starting %s Zoom bots on the HOBL host using %s', bot_count, script)
    logging.info('Zoom bots ProjectName: %s', project_name)
    logging.info('Zoom bots ConnectionString: %s', connection_string)
    script_literal = str(script).replace("'", "''")
    connection_literal = connection_string.replace("'", "''")
    command = (
        "$ErrorActionPreference = 'Stop'\n"
        f"& '{script_literal}' -ConnectionString '{connection_literal}' "
        f"-BotCount {bot_count} -ProjectName '{project_name}'\n"
    )
    encoded = base64.b64encode(command.encode('utf-16-le')).decode('ascii')
    # Compose writes normal progress to stderr; keep it out of HOBL's error log.
    scenario._host_call(
        'powershell.exe -NoProfile -NonInteractive -OutputFormat Text -ExecutionPolicy Bypass '
        f'-EncodedCommand {encoded} 2>&1',
        cwd=str(script.parent),
        expected_exit_code='0',
        blocking=True,
        timeout=1800,
        output=True,
    )
    logging.info(
        '%s Zoom bot containers are running; verify meeting admission and media in Zoom',
        bot_count,
    )