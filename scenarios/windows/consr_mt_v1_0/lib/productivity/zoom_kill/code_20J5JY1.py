# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

import logging


def run(scenario):
    logging.debug('Executing code block: code_20J5JY1.py')
    logging.info('Stopping Zoom on the DUT')
    scenario._call(
        [
            'powershell.exe',
            '-NoProfile -NonInteractive -Command "'
            "$ErrorActionPreference = 'Stop'; "
            "$processes = @(Get-Process | Where-Object ProcessName -eq 'Zoom'); "
            "if ($processes.Count -eq 0) { Write-Output 'Zoom is not running' }; "
            "foreach ($process in $processes) { "
            "Write-Output ('Stopping Zoom PID: ' + $process.Id); "
            'Stop-Process -Id $process.Id -Force -ErrorAction Stop '
            '}"',
        ],
        expected_exit_code='0',
        fail_on_exception=True,
        timeout=30,
    )