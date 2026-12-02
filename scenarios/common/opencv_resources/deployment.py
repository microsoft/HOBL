# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

from pathlib import Path

from .versions import prepared_group


def stage_resources(scenario, windows):
    # A prep marker caches installed tools, not scripts. Leave the stock recipe's
    # resource directory intact when the host switches back to another checkout.
    module = scenario.module
    target = scenario.dut_exec_path + ('\\' if windows else '/') + module + '_compare_resources'
    scenario._remote_make_dir(target)
    common = Path(__file__).resolve().parent
    source = common.parents[1] / ('windows' if windows else 'macos') / module / scenario.resources
    files = ([module + '_prep.ps1', module + '_run.ps1', module + '_env.ps1', 'Get-OpenCvWorkspace.ps1',
              '.vsconfig_arm64', '.vsconfig_x64'] if windows else [module + '_prep.sh', module + '_run.sh'])
    for folder, names in ((source, files), (common, ('prepare.cmake', 'recipes.cmake', 'inventory.cmake'))):
        for name in names:
            scenario._upload(str(folder / name), target, check_modified=False)
    return target


def prepare_groups(scenario, invoke):
    groups = {}
    versions = scenario.config['versions']
    try:
        for ref in versions:
            groups[ref] = prepared_group(invoke(ref))
    finally:
        if len(groups) != len(versions):
            scenario._copy_data_from_remote(scenario.result_dir)
    return groups
