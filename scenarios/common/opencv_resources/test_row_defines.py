# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from .results import report_series
from .test_results import configuration


HERE = Path(__file__).resolve().parent


class RowDefines(unittest.TestCase):
    def test_normalization_and_identity(self):
        for win in (True, False):
            base = configuration(win)
            self.assertNotIn('cmake_defines', base)
            self.assertEqual(base, configuration(win, cmake_defines='default'))
            for value in ('ENABLE_A=ON,WITH_B=OFF', 'WITH_B=OFF,ENABLE_A=ON'):
                row = configuration(win, cmake_defines=value)
                self.assertEqual(row, {**base, 'cmake_defines': 'ENABLE_A=ON,WITH_B=OFF'})
                self.assertNotEqual(report_series('dut', base, {}), report_series('dut', row, {}))
            for bad in ('', 'ENABLE_A=ON,', 'ENABLE_A=ON,ENABLE_A=OFF', 'ENABLE_A=YES',
                        'CMAKE_CXX_COMPILER=OFF', 'BUILD_LIST=ON', 'WITH_B=OFF;ON'):
                with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'cmake_defines'):
                    configuration(win, cmake_defines=bad)

    @unittest.skipUnless(os.name == 'nt' and shutil.which('pwsh'), 'PowerShell 7 required')
    def test_windows_prep_transports_one_argument_or_none(self):
        source = HERE.parents[1] / 'windows/opencv_build/opencv_build_resources/opencv_build_prep.ps1'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / source.name
            shutil.copyfile(source, script)
            (root / 'Get-OpenCvWorkspace.ps1').write_text('@{root=$PSScriptRoot}\n')
            (root / 'opencv_build_env.ps1').write_text(
                '$nativeArch="x64"\nfunction cmake { $args | ConvertTo-Json -AsArray -Compress; $global:LASTEXITCODE=0 }\n')
            request = 'ENABLE_A=ON,WITH_B=OFF'
            for value in (None, request):
                cmd = ['pwsh', '-NoProfile', '-File', script, '-OpenCVVersion', '5.x']
                if value:
                    cmd.append('-CMakeDefines:' + value)
                args = json.loads(subprocess.check_output(cmd))
                self.assertIn('-DVERSION_LABEL=5.x', args)
                self.assertFalse(any(len(a) < 2 for a in args))
                self.assertEqual([a for a in args if 'ROW_DEFINES' in a],
                                 ['-DOPENCV_ROW_DEFINES:STRING=' + request] if value else [])

    @unittest.skipUnless(shutil.which('cmake'), 'CMake required')
    def test_project_declares_and_accepts_each_requested_option(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'CMakeLists.txt').write_text('''cmake_minimum_required(VERSION 3.24)
project(boolean_fixture NONE)
option(ENABLE_A "Option A" OFF)
option(OPENCV_B "Option B" ON)
option(WITH_OWNED "Recipe-owned option" OFF)
if(FALSE)
  option(ENABLE_UNAVAILABLE "Only visible on another platform" OFF)
endif()
option(ENABLE_FORCED "Overridden by project" OFF)
set(ENABLE_FORCED OFF CACHE BOOL "" FORCE)
''')
            script = root / 'fixture.cmake'
            script.write_text('''cmake_minimum_required(VERSION 3.24)
include("${HELPER}")
hobl_row_options(args "${REQUEST}" "${CMAKE_CURRENT_LIST_DIR}/CMakeLists.txt" -DWITH_OWNED:BOOL=OFF)
execute_process(COMMAND "${CMAKE_COMMAND}" --fresh -S . -B build ${args} COMMAND_ERROR_IS_FATAL ANY)
hobl_check_row_options("build/CMakeCache.txt" "receipt.txt" ${args})
''')
            def invoke(request):
                return subprocess.run(['cmake', f'-DHELPER={HERE / "row-defines.cmake"}',
                                       f'-DREQUEST={request}', '-P', script], cwd=root,
                                      capture_output=True, text=True)
            ok = invoke('OPENCV_B=OFF,ENABLE_A=ON')
            self.assertEqual(ok.returncode, 0, ok.stderr)
            self.assertEqual((root / 'receipt.txt').read_text().splitlines()[1:],
                             ['ENABLE_A\tON\tENABLE_A:BOOL=ON', 'OPENCV_B\tOFF\tOPENCV_B:BOOL=OFF'])
            for value, error in [('ENABLE_TYPO=ON', 'no public option'), ('ENABLE_A=OFF,ENABLE_A=ON', 'Duplicate'),
                                 ('ENABLE_UNAVAILABLE=ON', 'configured'), ('ENABLE_FORCED=ON', 'configured'),
                                 ('WITH_OWNED=OFF', 'cannot override'), ('CMAKE_GENERATOR=OFF', 'Invalid')]:
                with self.subTest(value=value):
                    bad = invoke(value)
                    self.assertNotEqual(bad.returncode, 0)
                    self.assertIn(error, bad.stderr)

    @unittest.skipUnless(os.name == 'nt' and os.environ.get('HOBL_TEST_PCH_GENERATOR'),
                         'set HOBL_TEST_PCH_GENERATOR to an available native MSVC generator')
    def test_native_world_pch_evidence(self):
        generator = os.environ['HOBL_TEST_PCH_GENERATOR']
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            world = root / 'modules' / 'world'
            world.mkdir(parents=True)
            (root / 'CMakeLists.txt').write_text('cmake_minimum_required(VERSION 3.24)\n'
                                                 'project(fixture CXX)\nadd_subdirectory(modules/world)\n')
            (world / 'CMakeLists.txt').write_text('add_library(opencv_world STATIC file.cpp)\n'
                                                  'target_precompile_headers(opencv_world PRIVATE opencv2/core.hpp)\n')
            (world / 'opencv2').mkdir()
            (world / 'opencv2' / 'core.hpp').write_text('#pragma once\n')
            (world / 'file.cpp').write_text('int fixture(){return 1;}\n')
            build, log = root / 'build', root / 'build.log'
            def run(args):
                p = subprocess.run(args, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                self.assertEqual(p.returncode, 0, p.stdout.decode(errors='replace'))
                return p.stdout
            run(['cmake', '-S', root, '-B', build, '-G', generator, '-DCMAKE_BUILD_TYPE=Release'])
            log.write_bytes(run(['cmake', '--build', build, '--config', 'Release', '--verbose']))
            helper = HERE.parents[1] / 'windows/opencv_build/opencv_build_resources/Get-OpenCvWorldPch.ps1'
            def evidence():
                # Pass args through the environment to keep paths with spaces intact.
                env = dict(os.environ, PCH_TOOL=str(helper), PCH_BUILD=str(build), PCH_LOG=str(log))
                out = subprocess.check_output(['pwsh', '-NoProfile', '-Command',
                                               '& $env:PCH_TOOL $env:PCH_BUILD $env:PCH_LOG -RequireCore | ConvertTo-Json'],
                                              env=env)
                return json.loads(out)
            proof = evidence()
            self.assertTrue(proof['verified'], proof)
            for name in proof['artifacts']:
                (build / name).unlink()
            self.assertFalse(evidence()['verified'])
