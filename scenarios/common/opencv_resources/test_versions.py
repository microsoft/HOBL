# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

"""Run from the repo root: python -m unittest scenarios.common.opencv_resources.test_versions"""
from pathlib import Path
import hashlib
import json
import os
import platform
import plistlib
import shutil
import subprocess
import tempfile
import unittest

from .results import loop_result
from .compile_inputs import configured_inputs, verified_json
from .versions import prepared_group, selected_versions


class VersionTests(unittest.TestCase):
    def test_selection(self):
        self.assertEqual(selected_versions('both'), ('4.x', '5.x'))
        self.assertEqual(selected_versions('4.10'), ('4.10.0',))
        with self.assertRaises(ValueError):
            selected_versions('../4.x')

    @unittest.skipUnless(os.name == 'nt' or platform.system() == 'Darwin', 'Windows or macOS DUT tools required')
    def test_fetch_configure_and_replay(self):
        # A real local Git remote and tiny CMake build; no installs, GitHub or lab equipment.
        with tempfile.TemporaryDirectory(prefix='hobl opencv ') as tmp:
            root = Path(tmp)
            origin = root / 'upstream'
            origin.mkdir()
            win = os.name == 'nt'
            module = 'opencv_build' if win else 'mac_opencv_build'
            resources = root / 'hobl_bin' / (module + '_resources')
            resources.mkdir(parents=True)
            for f in Path(__file__).parent.glob('*.cmake'):
                shutil.copyfile(f, resources / f.name)
            scenario = Path(__file__).resolve().parents[2] / ('windows' if win else 'macos') / module
            shutil.copytree(scenario / resources.name, resources, dirs_exist_ok=True)
            url = 'https://github.com/opencv/opencv.git'
            env = dict(os.environ, GIT_CONFIG_GLOBAL=str(root / 'gitconfig'), GIT_CONFIG_NOSYSTEM='1',
                       GIT_ALLOW_PROTOCOL='file')

            def run(*cmd, check=True, **extra_env):
                return subprocess.run(cmd, cwd=origin, env={**env, **extra_env}, capture_output=True,
                                      text=True, errors='replace', check=check)

            def prep(version, tool=None, compiler=None, recipe=None, success=True, volume=None):
                if win:
                    cmd = ['pwsh', '-NoProfile', '-File', resources / (module + '_prep.ps1'),
                           '-OpenCVVersion', version]
                    for flag, value in (('-BuildTool', tool), ('-Compiler', compiler), ('-BuildConfig', recipe),
                                        ('-WorkspaceVolume', volume)):
                        if value is not None:
                            cmd.extend((flag, value))
                else:
                    cmd = ['zsh', resources / (module + '_prep.sh'), version, recipe or 'compare', tool or 'ninja',
                           compiler or 'apple-clang']
                p = run(*cmd, check=False)
                self.assertEqual(p.returncode == 0, success, p.stdout + p.stderr)
                if success:
                    return prepared_group(p.stdout)
                self.assertNotIn('HOBL_OPENCV_COMMIT=', p.stdout)
                return p.stdout + p.stderr

            run('git', 'config', '--global', f'url.{origin.as_uri()}.insteadOf', url)
            run('git', 'init', '-b', '4.x')
            run('git', 'config', 'user.name', 'Fixture')
            run('git', 'config', 'user.email', 'fixture@example.invalid')
            (origin / 'CMakeLists.txt').write_text(
                'cmake_minimum_required(VERSION 3.24)\nproject(fixture C CXX)\n'
                'set(CMAKE_RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/bin")\n'
                'set(late "${CMAKE_BINARY_DIR}/generated.cpp")\n'
                'add_custom_command(OUTPUT "${late}" COMMAND "${CMAKE_COMMAND}" -E copy '
                '"${CMAKE_SOURCE_DIR}/template.in" "${late}" DEPENDS template.in)\n'
                'set_source_files_properties("${late}" PROPERTIES COMPILE_DEFINITIONS FIXTURE_DISPATCH=1)\n'
                'add_executable(opencv_version version.c "${late}")\ninstall(TARGETS opencv_version DESTINATION bin)\n')
            (origin / 'template.in').write_bytes(b'int generated_function() { return 1; }\n')
            (origin / 'version.c').write_text('#include <stdlib.h>\nint main(void) { return getenv("HOBL_FIXTURE_BAD_PRODUCT") != NULL; }\n')
            run('git', 'add', '.')
            run('git', 'commit', '-m', 'release')
            original = run('git', 'rev-parse', 'HEAD').stdout.strip()
            run('git', 'tag', '-a', '4.10.0', '-m', 'annotated')
            run('git', 'branch', '5.x')

            self.assertEqual([prep(v)['opencv_commit'] for v in selected_versions('both')], [original, original])
            run('git', 'commit', '--allow-empty', '-m', 'new tip')
            updated = run('git', 'rev-parse', 'HEAD').stdout.strip()
            work = resources.parent / 'opencv_build_work'
            self.assertEqual(prep('4.x')['opencv_commit'], updated)
            self.assertEqual(prep(selected_versions('4.10')[0])['opencv_commit'], original)
            primary = prep(original)
            self.assertEqual(primary['opencv_commit'], original)
            self.assertFalse((work / ('b-' + primary['group']) / 'generated.cpp').exists())
            prep('99.99.0', success=False)

            other_tool = 'msbuild' if win else 'make'
            other_compiler = 'msvc' if win else 'apple-clang'
            baseline = prep(original, other_tool, other_compiler)
            legacy = prep(original, other_tool, other_compiler, 'legacy')
            self.assertEqual(len({g['group'] for g in (primary, baseline, legacy)}), 3)
            prep(original, 'unavailable', success=False)
            builds = [primary, baseline]
            if win:
                # Specify only one switch: the complementary platform default must remain active.
                builds += [prep(original, compiler='msvc'), prep(original, tool='msbuild')]
                self.assertEqual(len({g['group'] for g in builds}), 4)
                drive = root.drive[0].upper()
                fs = run('pwsh', '-NoProfile', '-Command', f'(Get-Volume -DriveLetter {drive}).FileSystem').stdout.strip()
                if fs in ('NTFS', 'ReFS'):
                    wrong = 'ReFS' if fs == 'NTFS' else 'NTFS'
                    self.assertIn('No fallback', prep(original, volume=f'{drive}-{wrong}', success=False))
                    volume = f'{drive}-{fs}'
                    placed = prep(original, volume=volume)
                    self.assertNotEqual(primary['group'], placed['group'])
                    builds.append(placed)
            for g in builds:
                if win:
                    cmd = ['pwsh', '-NoProfile', '-File', resources / (module + '_run.ps1'),
                           '-OpenCVVersion', original, '-Commit', original, '-Group', g['group'],
                           '-Phase', 'measured', '-Loop', '1']
                    if fs in ('NTFS', 'ReFS') and g == placed:
                        cmd.extend(('-WorkspaceVolume', volume))
                else:
                    cmd = ['zsh', resources / (module + '_run.sh'), original, original, g['group'], 'measured', '1']
                p = run(*cmd, check=False)
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                self.assertEqual(loop_result(p.stdout)['status'], 'passed')
                logs = root / 'hobl_data' / 'opencv_raw' / g['group']
                self.assertTrue((logs / 'measured_1_check.log').is_file())
                self.assertIn('EXECUTABLE opencv_version', (logs / 'targets.txt').read_text())
                if g == primary:
                    capture = run(g['cmake_executable'], '-DGROUP=' + g['group'], '-DCOMMIT=' + original,
                                  '-DMODEL_ID=' + g['compile_inputs_id'], '-P', resources / 'generated.cmake')
                    marker, digest = capture.stdout.strip().split('=')
                    self.assertEqual(marker, 'HOBL_OPENCV_GENERATED')
                    file = logs / 'compile-inputs.json'
                    opts, generated = configured_inputs(verified_json(file, g['compile_inputs_id']),
                        verified_json(logs / 'generated-inputs.json', digest), set((logs / 'targets.txt').read_text().splitlines()), file)
                    self.assertEqual(generated['build/generated.cpp'], hashlib.sha256((origin / 'template.in').read_bytes()).hexdigest())
                    contexts = opts['EXECUTABLE opencv_version', 'build/generated.cpp', 'CXX']
                    self.assertTrue(any('FIXTURE_DISPATCH=1' in defines for _, defines in contexts))
                if not win and g == baseline:
                    device = run('df', '-P', str(work)).stdout.splitlines()[-1].split()[0]
                    volume_info = plistlib.loads(run('diskutil', 'info', '-plist', device).stdout.encode())
                    checked = run(*cmd, 'APFS', check=False)
                    self.assertEqual(checked.returncode == 0, volume_info.get('FilesystemType') == 'apfs',
                                     checked.stdout + checked.stderr)
                    self.assertTrue((logs / 'measured_1_workspace.log').is_file())
                if win and fs in ('NTFS', 'ReFS') and g == placed:
                    placement = json.loads((logs / 'measured_1_workspace.json').read_text(encoding='utf-8-sig'))
                    self.assertEqual((placement['drive'], placement['filesystem']), (drive, fs))
                    self.assertTrue(Path(placement['paths']['program']).is_file())
                    self.assertTrue(Path(placement['paths']['git']).is_dir())
                    cache = Path(placement['paths']['download_cache'])
                    cache.rmdir()
                    run('pwsh', '-NoProfile', '-Command',
                        'New-Item -ItemType Junction -Path $env:CACHE -Target $env:FIXTURE_TARGET | Out-Null',
                        CACHE=str(cache), FIXTURE_TARGET=str(origin))
                    try:
                        self.assertIn('Redirected OpenCV workspace', prep(original, volume=volume, success=False))
                    finally:
                        cache.rmdir()
                    pin = resources.parent / 'prep_status' / 'opencv_build_vs2022.txt'
                    pin.parent.mkdir(exist_ok=True)
                    pin.write_text(str(root / 'other-vs'))
                    check = run(*cmd, check=False)
                    self.assertNotEqual(check.returncode, 0)
                    self.assertIn('Provisioned VS instance', check.stderr)
                    self.assertIn('other-vs', check.stderr)
                    self.assertNotIn('HOBL_OPENCV_LOOP=', check.stdout)
                    pin.unlink()
                if g == primary:
                    check = run(*cmd, check=False, HOBL_FIXTURE_BAD_PRODUCT='1')
                    self.assertNotEqual(check.returncode, 0)
                    failed = loop_result(check.stdout)
                    self.assertEqual(failed['status'], 'failed')
                    self.assertIn('check failed', failed['reason'])
                    self.assertGreaterEqual(failed['seconds'], 0)
                    # A clean failure must never reuse the previous successful elapsed time.
                    (work / ('b-' + g['group']) / 'build.ninja').unlink()
                    check = run(*cmd, check=False)
                    self.assertNotEqual(check.returncode, 0)
                    failed = loop_result(check.stdout)
                    self.assertIn('clean failed', failed['reason'])
                    self.assertIsNone(failed['seconds'])

            (work / '4.x' / 'src' / 'version.c').write_text('modified\n')
            self.assertIn('local changes', prep('4.x', success=False))
            self.assertEqual((work / '4.x' / 'src' / 'version.c').read_text(), 'modified\n')
