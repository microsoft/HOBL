# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

from pathlib import Path
import re

from .versions import prepared_group


def stage_resources(scenario, windows):
    # A prep marker caches installed tools, not scripts. Leave the stock recipe's
    # resource directory intact when the host switches back to another checkout.
    if scenario.config.get('part_loops') and scenario.host_version == 'Unknown':
        raise ValueError('Part comparison needs an identifiable HOBL host stamp; check hobl_version.txt before running')
    module = scenario.module
    scenario.build_owners = {}
    target = scenario.dut_exec_path + ('\\' if windows else '/') + module + '_compare_resources'
    scenario._remote_make_dir(target)
    common = Path(__file__).resolve().parent
    source = common.parents[1] / ('windows' if windows else 'macos') / module / scenario.resources
    files = ([module + '_prep.ps1', module + '_run.ps1', module + '_env.ps1', 'Get-OpenCvWorkspace.ps1',
              'Get-OpenCvBuildStorage.ps1', 'Remove-OpenCvBuild.ps1', '.vsconfig_arm64', '.vsconfig_x64'] if windows
             else [module + '_prep.sh', module + '_run.sh', 'remove-build.sh'])
    configs = ['prepare.cmake', 'reserve-build.cmake', 'recipes.cmake', 'inventory.cmake', 'generated.cmake',
               'openexr-dependency.cmake', 'openexr-vcpkg-revision.txt']
    if windows:
        configs.extend(('webp-clang-cl.cmake', 'arm64-clang-cl.cmake', 'aligned-arm64-world.cmake'))
        if 'llvm_root' in scenario.config:
            files.append('Get-OpenCvLlvmIdentity.ps1')
    if 'cmake_defines' in scenario.config:
        configs.append('row-defines.cmake')
        if windows and scenario.config['compiler'] == 'msvc':
            files.append('Get-OpenCvWorldPch.ps1')
    if scenario.config.get('part_loops'):
        configs.extend(('part_rules.cmake', 'part_build.py'))
        if windows:
            configs.extend(('PartLogger.cs', 'PartLogger.proj', 'PartCpu.cs', 'part_files.targets', 'parts-python.cmake'))
    for folder, names in ((source, files), (common, configs)):
        for name in names:
            scenario._upload(str(folder / name), target, check_modified=False)
    slash = '\\' if windows else '/'
    hooks = target + slash + 'aligned-hooks'
    scenario._remote_make_dir(hooks)
    scenario._upload(str(common / 'aligned-hooks' / 'PRE_FINALIZE.cmake'), hooks, check_modified=False)
    if windows:
        app_dir = hooks + slash + 'version'
        scenario._remote_make_dir(app_dir)
        scenario._upload(str(common / 'aligned-hooks' / 'version' / 'CMakeLists.txt'), app_dir, check_modified=False)
    return target


def prepare_groups(scenario, invoke):
    groups = {}
    versions = scenario.config['versions']
    try:
        for ref in versions:
            groups[ref] = prepared_group(invoke(ref), pinned_llvm='llvm_root' in scenario.config)
    finally:
        if len(groups) != len(versions):
            scenario._copy_data_from_remote(scenario.result_dir)
    return groups


def capture_generated(scenario, group):
    slash = '\\' if scenario.platform.lower() == 'windows' else '/'
    args = (f"-DGROUP={group['group']} -DCOMMIT={group['opencv_commit']} -DMODEL_ID={group['compile_inputs_id']} "
            f'-P "{scenario.target}{slash}generated.cmake"')
    output = scenario._call([group['cmake_executable'], args])
    ids = re.findall(r'^HOBL_OPENCV_GENERATED=([0-9a-f]{64})\r?$', output, re.MULTILINE)
    if len(ids) != 1:
        raise ValueError(f"No unique generated-input receipt for OpenCV group {group['group']}: {output[-500:]}")
    return ids[0]
