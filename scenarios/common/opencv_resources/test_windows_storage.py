# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

"""Offline Windows storage-policy test using the scenario's real prep and loop entry points."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from .results import loop_result
from .versions import prepared_group


# Called by bootstrap, classic install, configure, MSBuild clean/build, install and verify.
# Ask Windows independently of PowerShell and record the volume of a file actually created there.
PROBE = r'''
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
int wmain(int argc, wchar_t **argv) {
    wchar_t temp[MAX_PATH], file[MAX_PATH], mount[MAX_PATH], id[MAX_PATH];
    typedef DWORD (WINAPI *temp_fn)(DWORD, LPWSTR);
    temp_fn get = (temp_fn)GetProcAddress(GetModuleHandleW(L"kernel32"), "GetTempPath2W");
    DWORD len = (get ? get : GetTempPathW)(MAX_PATH, temp);
    if (!len || len >= MAX_PATH || !GetTempFileNameW(temp, L"cv", 0, file) ||
        !GetVolumePathNameW(file, mount, MAX_PATH) ||
        !GetVolumeNameForVolumeMountPointW(mount, id, MAX_PATH)) return 1;
    FILE *f = _wfopen(_wgetenv(L"FIXTURE_LOG"), L"a, ccs=UTF-8");
    if (!f) return 2;
    fwprintf(f, L"%ls\t%ls\t%ls", argc > 1 ? argv[1] : L"verify", file, id);
    const wchar_t *names[] = {L"TEMP", L"TMP", L"TMPDIR", L"VCPKG_DOWNLOADS",
                              L"VCPKG_DEFAULT_BINARY_CACHE", L"VCPKG_BINARY_SOURCES", L"X_VCPKG_ASSET_SOURCES"};
    for (int i = 0; i < sizeof(names)/sizeof(names[0]); i++) fwprintf(f, L"\t%ls", _wgetenv(names[i]));
    for (int i = 2; i < argc; i++) fwprintf(f, L"\t%ls", argv[i]);
    fwprintf(f, L"\n");
    return fclose(f) != 0;
}
'''

PROJECT = '''cmake_minimum_required(VERSION 3.24)
project(fixture C CXX)
get_filename_component(probe "${CMAKE_PREFIX_PATH}/../../vcpkg.exe" ABSOLUTE)
execute_process(COMMAND "${probe}" configure COMMAND_ERROR_IS_FATAL ANY)
file(WRITE "${CMAKE_BINARY_DIR}/Directory.Build.targets"
  "<Project><Target Name='ProbeTemp' BeforeTargets='Clean' Condition=\\"'$(MSBuildProjectName)'=='opencv_version'\\"><Exec Command='&quot;${probe}&quot; clean'/></Target></Project>")
add_executable(opencv_version probe.c)
add_custom_command(TARGET opencv_version POST_BUILD COMMAND opencv_version build)
install(TARGETS opencv_version DESTINATION bin)
install(CODE "execute_process(COMMAND \\"$<TARGET_FILE:opencv_version>\\" install-stage COMMAND_ERROR_IS_FATAL ANY)")
'''


@unittest.skipUnless(os.name == 'nt' and shutil.which('pwsh') and shutil.which('cmake'), 'Windows DUT tools required')
class WindowsStorageTests(unittest.TestCase):
    def test_selected_volume_in_independent_msbuild_processes(self):
        common = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory(prefix='cv fixture ') as tmp:
            root = Path(tmp)
            resources = root / 'bin' / 'resources'
            shutil.copytree(common.parents[1] / 'windows/opencv_build/opencv_build_resources', resources)
            for path in common.glob('*.cmake'):
                shutil.copyfile(path, resources / path.name)
            work = resources.parent / 'opencv_build_work'
            scratch = work / 'scratch/tmp'
            inherited = root / 'inherited'
            inherited.mkdir()
            log = root / 'stages.txt'
            env = dict(os.environ, GIT_CONFIG_GLOBAL=str(root / 'gitconfig'), GIT_CONFIG_NOSYSTEM='1',
                       GIT_ALLOW_PROTOCOL='file', FIXTURE_LOG=str(log), TEMP=str(inherited), TMP=str(inherited),
                       TMPDIR=str(inherited), VCPKG_DOWNLOADS=str(inherited), VCPKG_DEFAULT_BINARY_CACHE=str(inherited),
                       VCPKG_BINARY_SOURCES='clear', X_VCPKG_ASSET_SOURCES='x-block-origin')

            def run(*cmd, cwd=root, error=None):
                p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, errors='replace')
                self.assertEqual(p.returncode == 0, error is None, p.stdout + p.stderr)
                if error:
                    self.assertIn(error, p.stderr)
                    self.assertNotIn('HOBL_OPENCV_LOOP=', p.stdout)
                return p.stdout.strip()

            def origin(name, branch, files, url):
                repo = root / name
                repo.mkdir()
                run('git', 'init', '-b', branch, cwd=repo)
                for filename, body in files.items():
                    (repo / filename).write_text(body)
                run('git', 'add', '.', cwd=repo)
                run('git', '-c', 'user.name=Fixture', '-c', 'user.email=test@example.invalid',
                    'commit', '-m', 'fixture', cwd=repo)
                run('git', 'config', '--file', env['GIT_CONFIG_GLOBAL'], f'url.{repo.as_uri()}.insteadOf', url)
                return run('git', 'rev-parse', 'HEAD', cwd=repo)

            # Only replace the package checkout and installer, not the OpenEXR setup script/CLI contract.
            revision = origin('package', '2026.10.16', {'probe.c': PROBE, 'bootstrap-vcpkg.bat': '''
@echo off
cl /nologo probe.c /Fe:vcpkg.exe || exit /b 1
mkdir installed\\%VSCMD_ARG_TGT_ARCH%-windows-static-md\\share\\openexr
type nul >installed\\%VSCMD_ARG_TGT_ARCH%-windows-static-md\\share\\openexr\\OpenEXRConfig.cmake
.\\vcpkg.exe bootstrap
'''}, 'https://github.com/microsoft/vcpkg.git')
            (resources / 'openexr-vcpkg-revision.txt').write_text(revision)
            commit = origin('project', '4.x', {'CMakeLists.txt': PROJECT, 'probe.c': PROBE},
                            'https://github.com/opencv/opencv.git')
            pwsh = [shutil.which('pwsh'), '-NoProfile']
            fs = run(*pwsh, '-Command', f'(Get-Volume -DriveLetter {root.drive[0]}).FileSystem')
            volume = f'{root.drive[0]}-{fs}'
            prep = [*pwsh, '-File', resources / 'opencv_build_prep.ps1', '-OpenCVVersion', '4.x',
                    '-BuildTool', 'msbuild', '-Compiler', 'msvc', '-WorkspaceVolume']
            run(*prep, f'{root.drive[0]}-{"ReFS" if fs == "NTFS" else "NTFS"}', error='No fallback')
            self.assertFalse(work.exists())
            group = prepared_group(run(*prep, volume))
            raw = root / 'hobl_data/opencv_raw' / group['group']
            config = dict(line.split('=', 1) for line in (raw / 'configuration.txt').read_text().splitlines())
            self.assertEqual(config['storage_policy'], 'selected-volume-v1')
            selected = config['workspace_volume_id']
            self.assertEqual((Path(config['prep_os_temp']), config['prep_temp_volume_id']), (scratch, selected))
            loop = [*pwsh, '-File', resources / 'opencv_build_run.ps1', '-OpenCVVersion', '4.x', '-Commit', commit,
                    '-WorkspaceVolume', volume, '-Group', group['group'], '-Phase']
            for phase in ('warmup', 'measured'):
                self.assertEqual(loop_result(run(*loop, phase, '-Loop', '1'))['status'], 'passed')
                storage = json.loads((raw / f'{phase}_1_build_storage.json').read_bytes())
                self.assertEqual((storage['requested_workspace'], storage['requested_volume_id']), (volume, selected))
                for path in storage['paths'].values():
                    self.assertEqual(path['volume_id'], selected, path)
                self.assertEqual(Path(storage['paths']['download_cache']['path']), work / '4.x/src/.cache')
                self.assertEqual(Path(storage['paths']['vcpkg_buildtrees']['path']), work / f'deps/vcpkg-{revision}/buildtrees')
            stages = []
            for line in log.read_text(encoding='utf-8-sig').splitlines():
                stage, file, observed, temp, tmp_, tmpdir, downloads, archives, sources, assets, *args = line.split('\t')
                stages.append(stage)
                self.assertEqual(observed.lower(), selected.lower())
                self.assertTrue(Path(file).is_file())
                self.assertEqual({Path(file).parent, Path(temp), Path(tmp_), Path(tmpdir)}, {scratch})
                self.assertEqual((Path(downloads), Path(archives), sources, assets),
                                 (work / 'deps/downloads', work / 'deps/archives', 'clear;default,readwrite', 'clear'))
                if stage == 'install':
                    self.assertEqual(args, [f"openexr:{group['architecture']}-windows-static-md",
                                            f"--vcpkg-root={(work / f'deps/vcpkg-{revision}').as_posix()}", '--classic'])
            self.assertEqual(stages, ['bootstrap', 'install', 'configure'] + ['clean', 'build', 'install-stage', 'verify'] * 2)

            # Omit the selection in both RPCs. The same native project should now see the inherited scratch.
            default = prepared_group(run(*prep[:-1]))
            self.assertNotEqual(default['group'], group['group'])
            self.assertEqual(loop_result(run(*pwsh, '-File', resources / 'opencv_build_run.ps1',
                '-OpenCVVersion', '4.x', '-Commit', commit, '-Group', default['group'], '-Phase', 'measured', '-Loop', '1'))['status'], 'passed')
            for line in log.read_text(encoding='utf-8-sig').splitlines()[len(stages):]:
                _, file, _, temp, tmp_, tmpdir, downloads, archives, sources, assets, *_ = line.split('\t')
                for path in (Path(file).parent, temp, tmp_, tmpdir, downloads, archives):
                    self.assertTrue(inherited.samefile(path))
                self.assertEqual((sources, assets), ('clear', 'x-block-origin'))

            # Faults which don't require a second physical disk or running as SYSTEM.
            env.update(FIXTURE_RUN=str(resources / 'opencv_build_run.ps1'), FIXTURE_INHERITED=str(inherited))
            invoke = (f"& $env:FIXTURE_RUN -WorkspaceVolume {volume} -OpenCVVersion 4.x -Commit {commit} "
                      f"-Group {group['group']} -Phase measured -Loop 2")
            for fault, key, reason in [('wrong-id', 'TEMP', 'wrong-volume'), ('unknown-id', 'TEMP', 'No unique volume'),
                                       ('system-temp', 'os_temp', 'SystemTemp')]:
                with self.subTest(fault=fault):
                    env['FIXTURE_FAULT'] = fault
                    run(*pwsh, '-Command', '''
if ($env:FIXTURE_FAULT -eq 'system-temp') {
    Add-Type 'public static class HoblWindowsTemp { public static string Get() { return System.Environment.GetEnvironmentVariable("FIXTURE_INHERITED"); } }'
} else {
    function Get-FixtureVolume {
        [CmdletBinding()]param($DriveLetter, $FilePath)
        if ($FilePath -and $FilePath -eq $env:TEMP) {
            if ($env:FIXTURE_FAULT -eq 'wrong-id') { [pscustomobject]@{ UniqueId='wrong-volume' } }
        } else { Storage\\Get-Volume @PSBoundParameters }
    }
    Set-Alias Get-Volume Get-FixtureVolume
}
''' + invoke, error=reason)
                    failed = json.loads((raw / 'measured_2_build_storage.json').read_bytes())['paths'][key]
                    if fault == 'system-temp':
                        self.assertEqual(Path(failed['path']), inherited)
                    else:
                        self.assertEqual(failed['volume_id'], 'wrong-volume' if fault == 'wrong-id' else None)
                    self.assertFalse((raw / 'measured_2_clean.log').exists())

            # Same-volume junction in an ancestor must fail, even though its volume ID still matches.
            scratch.parent.rename(work / 'original')
            run(*pwsh, '-Command', f"New-Item -ItemType Junction -Path '{scratch.parent}' -Target '{work / 'original'}'")
            try:
                run(*prep, volume, error='Redirected OpenCV workspace')
                run(*loop, 'measured', '-Loop', '2', error='Redirected OpenCV workspace')
            finally:
                scratch.parent.rmdir()
            self.assertFalse((raw / 'measured_2_clean.log').exists())
