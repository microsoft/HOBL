# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

import logging
import re
from pathlib import Path


def register_tree(scenario, output):
    groups = re.findall(r'^HOBL_OPENCV_GROUP=([0-9a-f]{16})\r?$', output, re.MULTILINE)
    owners = re.findall(r'^HOBL_OPENCV_OWNER=([0-9a-f]{32})\r?$', output, re.MULTILINE)
    if len(groups) != 1 or len(owners) != 1 or groups[0] in scenario.build_owners:
        raise ValueError('Missing or ambiguous OpenCV build directory ownership')
    scenario.build_owners[groups[0]] = owners[0]
    return output


def cleanup_after_pass(scenario):
    if scenario.config.get('keep_build_dirs') or not scenario.all_loops_passed or scenario.collection_enabled == '0':
        logging.info('Keeping OpenCV build directories: retention requested, a loop failed or collection was disabled')
        return
    run = Path(scenario.result_dir)
    if not (run / '.PASS').is_file():
        raise ValueError('Will not clean OpenCV trees without a final passing archive')
    # Check every group's DUT-to-host receipt before removing the first tree.
    scored = {g['group'] for g in scenario.groups.values()}
    ordinary = (('warmup', scenario.config['warmup_loops']), ('measured', scenario.config['loops']))
    for group, owner in scenario.build_owners.items():
        raw = run / 'opencv_raw' / group
        if (raw / 'build-owner.txt').read_text(encoding='ascii') != owner:
            raise ValueError(f'Archive does not belong to this OpenCV attempt: {group}')
        phases = ordinary if group in scored else (('parts', scenario.config['part_loops']),)
        for phase, count in phases:
            for i in range(1, count + 1):
                if not (raw / f'{phase}_{i}_check.log').is_file():
                    raise ValueError(f'Missing archived product check for {group}: {phase}_{i}')
    for group, owner in scenario.build_owners.items():
        if scenario.platform.lower() == 'windows':
            command = ['pwsh', f'-NoProfile -File "{scenario.target}\\Remove-OpenCvBuild.ps1" '
                               f"-WorkspaceVolume {scenario.config['workspace_volume']} -Group {group} -Owner {owner}"]
        else:
            command = ['/bin/sh', f'"{scenario.target}/remove-build.sh" {group} {owner}']
        scenario._call(command)
        logging.info('Removed archived OpenCV build directory b-%s', group)
