# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

import json
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from . import part_build
from .deployment import stage_resources
from .parts_study import prepared_parts_python
from .results import loop_result
from .versions import prepared_group


@unittest.skipUnless(os.name == 'nt' and (os.environ.get('HOBL_TEST_CMAKE') or shutil.which('cmake')),
                     'Windows DUT CMake required')
class WindowsPartsPython(unittest.TestCase):
    def test_shadowing_pyenv_shim_and_unusable_selection(self):
        cmake = os.environ.get('HOBL_TEST_CMAKE') or shutil.which('cmake')
        with tempfile.TemporaryDirectory(prefix='parts pyenv ') as tmp:
            root = Path(tmp) / '.pyenv' / 'pyenv-win'
            shims, tools = root / 'shims', root / 'bin'
            shims.mkdir(parents=True)
            tools.mkdir()
            (shims / 'python').write_bytes(b'#!/bin/sh\nexit 1\n')
            (tools / 'pyenv.bat').write_text('@echo off\nif not "%~1 %~2"=="which python" exit /b 2\n'
                                              'echo %FIXTURE_PART_PYTHON%\n')
            env = dict(os.environ, USERPROFILE=tmp, FIXTURE_PART_PYTHON=sys.executable,
                       PATH=os.pathsep.join(map(str, (shims, Path(os.environ['SystemRoot']) / 'System32'))))
            for name in ('PYENV_ROOT', 'VIRTUAL_ENV', 'CONDA_PREFIX'):
                env.pop(name, None)
            args = [cmake, '-DPython3_FIND_REGISTRY=NEVER', '-DCMAKE_FIND_USE_CMAKE_SYSTEM_PATH=FALSE',
                    '-P', str(part_build.HERE / 'parts-python.cmake')]
            def invoke():
                return subprocess.run(args, cwd=tmp, env=env, text=True, stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT, check=True).stdout
            self.assertEqual(Path(prepared_parts_python(invoke())), Path(sys.executable))
            env['FIXTURE_PART_PYTHON'] = str(root / 'missing version' / 'python.exe')
            with self.assertRaises(subprocess.CalledProcessError) as failed:
                invoke()
            self.assertIn('which python', failed.exception.stdout)
            self.assertIn('missing version', failed.exception.stdout)
            self.assertNotIn('HOBL_OPENCV_PART_PYTHON=', failed.exception.stdout)


@unittest.skipUnless(os.environ.get('HOBL_TEST_GENERATOR'), 'opt-in native CMake fixture')
class NativeParts(unittest.TestCase):
    @unittest.skipUnless(os.name == 'nt' and os.environ.get('HOBL_TEST_GENERATOR') == 'Visual Studio 17 2022',
                         'native MSBuild required')
    def test_logger_uses_selected_host_with_no_adjacent_framework_dll(self):
        msbuild = shutil.which('msbuild')
        self.assertIsNotNone(msbuild)
        with tempfile.TemporaryDirectory(prefix='parts shared contract ') as tmp:
            host = Path(tmp) / 'Bin' / 'arm64'
            host.mkdir(parents=True)
            # A forwarding test host exercises the split layout without editing a VS installation.
            entry = host / 'MSBuild.cmd'
            entry.write_text('@echo off\n"%s" %%*\nexit /b %%errorlevel%%\n' % msbuild)
            result = subprocess.run([sys.executable, str(part_build.HERE / 'part_build.py'), 'check-msbuild', str(entry)],
                                    text=True, errors='replace', stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn('OpenCV MSBuild logger preflight passed.', result.stdout)

    def test_build_real_objects_and_replay_the_timeline(self):
        generator = os.environ['HOBL_TEST_GENERATOR']
        tool = {'Ninja': 'ninja', 'Unix Makefiles': 'make', 'Visual Studio 17 2022': 'msbuild'}[generator]
        cmake = os.environ.get('HOBL_TEST_CMAKE') or shutil.which('cmake')
        builder = shutil.which(tool)
        with tempfile.TemporaryDirectory(prefix='parts fixture ') as tmp:
            src, build = Path(tmp) / 'source tree', Path(tmp) / 'build'
            src.mkdir()
            (src / 'CMakeLists.txt').write_text('''cmake_minimum_required(VERSION 3.24)
project(parts CXX)
add_custom_command(OUTPUT "${CMAKE_BINARY_DIR}/generated.cpp" COMMAND "${CMAKE_COMMAND}" -E copy "${CMAKE_SOURCE_DIR}/unit.cpp.in" "${CMAKE_BINARY_DIR}/generated.cpp")
add_library(example STATIC "first file.cpp" second.cpp "${CMAKE_BINARY_DIR}/generated.cpp")
add_executable(app main.cpp)
target_link_libraries(app PRIVATE example)
''')
            for name, body in [('first file.cpp', 'int a() { return 1; }'), ('second.cpp', 'int b() { return 2; }'),
                               ('unit.cpp.in', 'int g() { return 3; }'),
                               ('main.cpp', 'int a(), b(), g(); int main() { return a()+b()+g()!=6; }')]:
                (src / name).write_text(body)
            opts = [] if tool == 'msbuild' else [
                '-DHOBL_PART_PYTHON=' + sys.executable,
                '-DCMAKE_PROJECT_TOP_LEVEL_INCLUDES=' + str(part_build.HERE / 'part_rules.cmake')]
            if os.environ.get('HOBL_TEST_CLANG_CL'):
                opts += ['-DCMAKE_CXX_COMPILER=clang-cl']
            subprocess.run([cmake, '-S', str(src), '-B', str(build), '-G', generator,
                            '-DCMAKE_BUILD_TYPE=Release', *opts], check=True)
            out = Path(tmp) / 'actions.json'
            subprocess.run([sys.executable, str(part_build.HERE / 'part_build.py'), 'build', cmake, builder, tool,
                            '2', str(out), 'fixture', 'pin', '1'], cwd=build, check=True)
            program = build / ('Release/app.exe' if tool == 'msbuild' else ('app.exe' if os.name == 'nt' else 'app'))
            subprocess.run([str(program)], check=True)
            data = json.loads(out.read_bytes())
            compiled = [e['sources'] for e in data.get('file_pass', data)['events'] if e['role'] == 'compile']
            self.assertCountEqual(compiled, [[str(path)] for path in
                (src / 'first file.cpp', src / 'second.cpp', build / 'generated.cpp', src / 'main.cpp')])
            self.assertEqual({'archive', 'link', 'custom'} - {e['role'] for e in data['events']}, set())
            self.assertTrue(all(0 <= e['start'] <= e['end'] <= data['wall'] for e in data['events']))
            self.assertFalse(any(arg.lower().startswith('/p:multiproc') for arg in data['command']))
            if tool == 'msbuild':
                subprocess.run([cmake, '--build', '.', '--target', 'clean', '--config', 'Release'], cwd=build, check=True)
                props = ['/p:MultiProcCL=true', '/p:MultiProcMaxCount=2',
                         '/p:EnforceProcessCountAcrossBuilds=true', '/p:EnableClServerMode=true']
                subprocess.run([sys.executable, str(part_build.HERE / 'part_build.py'), 'build', cmake, builder, tool,
                                '2', str(out), 'fixture', 'pin', '2', *props], cwd=build, check=True)
                subprocess.run([str(program)], check=True)
                tuned = json.loads(out.read_bytes())
                self.assertEqual(tuned['command'][-4:], props)
                self.assertIn(sorted(['first file.cpp', 'second.cpp', 'generated.cpp']),
                              [sorted(Path(s).name for s in e['sources']) for e in tuned['events'] if e['role'] == 'compile'])
                self.assertCountEqual([tuple(Path(s).name for s in e['sources']) for e in tuned['file_pass']['events']
                                       if e['role'] == 'compile'], [('main.cpp',), ('first file.cpp',),
                                                                     ('second.cpp',), ('generated.cpp',)])
                self.assertIn('/p:MultiProcCL=false', tuned['file_pass']['command'])

    @unittest.skipUnless((os.name == 'nt' or sys.platform == 'darwin') and os.environ.get('HOBL_TEST_SCENARIO'),
                         'opt-in native DUT script replay')
    def test_scored_and_diagnostic_rpc_on_separate_trees(self):
        tool = {'Ninja': 'ninja', 'Visual Studio 17 2022': 'msbuild', 'Unix Makefiles': 'make'}[
            os.environ['HOBL_TEST_GENERATOR']]
        windows = os.name == 'nt'
        compiler = ('clang-cl' if os.environ.get('HOBL_TEST_CLANG_CL') else 'msvc') if windows else 'apple-clang'
        module = 'opencv_build' if windows else 'mac_opencv_build'
        with tempfile.TemporaryDirectory(prefix='hobl parts ') as tmp:
            root = Path(tmp)
            origin = root / 'upstream'
            origin.mkdir()
            env = dict(os.environ, GIT_CONFIG_GLOBAL=str(root / 'gitconfig'), GIT_CONFIG_NOSYSTEM='1',
                       GIT_ALLOW_PROTOCOL='file')
            def run(args):
                result = subprocess.run(args, cwd=origin, env=env, text=True, errors='replace',
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                self.assertEqual(result.returncode, 0, result.stdout)
                return result.stdout
            run(['git', 'init', '-q'])
            (origin / 'CMakeLists.txt').write_text('''cmake_minimum_required(VERSION 3.24)
project(fixture C CXX)
set(CMAKE_RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/bin")
set(OPENCV_MODULES_BUILD "opencv_core" CACHE INTERNAL "")
add_library(opencv_world STATIC a.cpp b.cpp)
add_executable(opencv_version main.c)
target_link_libraries(opencv_version PRIVATE opencv_world)
install(TARGETS opencv_version DESTINATION bin)
''')
            for name, body in [('a.cpp', 'int a() {return 1;}'), ('b.cpp', 'int b() {return 2;}'),
                               ('main.c', 'int main(void) {return 0;}')]:
                (origin / name).write_text(body)
            run(['git', 'add', '.'])
            run(['git', '-c', 'user.name=Fixture', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'fixture'])
            pin = run(['git', 'rev-parse', 'HEAD']).strip()
            run(['git', 'config', '--global', f'url.{origin.as_uri()}.insteadOf', 'https://github.com/opencv/opencv.git'])
            hobl_bin = root / 'hobl_bin'
            scenario = SimpleNamespace(module=module, resources=module + '_resources', host_version='fixture',
                config={'part_loops': 1}, dut_exec_path=str(hobl_bin),
                _remote_make_dir=lambda target: Path(target).mkdir(parents=True, exist_ok=True),
                _upload=lambda file, dest, check_modified: shutil.copy2(file, dest))
            files = Path(stage_resources(scenario, windows))
            (files / 'openexr-dependency.cmake').write_text(
                'function(hobl_prepare_openexr out)\n'
                '  file(STRINGS "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/openexr-vcpkg-revision.txt" pin)\n'
                '  set(root "${WORK_ROOT}/deps/vcpkg-${pin}")\n'
                '  set(prefix "${root}/installed/${ARCH}-windows-static-md")\n'
                '  file(MAKE_DIRECTORY "${prefix}/share/openexr" "${root}/packages" "${root}/buildtrees")\n'
                '  set(${out} "${prefix}" PARENT_SCOPE)\nendfunction()\n')
            groups = []
            if windows:
                # The preflight and later diagnostic prep are different DUT RPCs.
                # Only preflight sees this environment; the pinned executable must survive.
                venv = root / 'diagnostic runtime'
                subprocess.run([sys.executable, '-m', 'venv', '--without-pip', str(venv)], check=True)
                expected_python = venv / 'Scripts' / 'python.exe'
            for phase in ('measured', 'parts'):
                if windows:
                    args = ['pwsh', '-NoProfile', '-File', files / (module + '_prep.ps1'), '-OpenCVVersion', pin,
                            '-BuildConfig', 'aligned_workload', '-BuildTool', tool, '-Compiler', compiler]
                else:
                    args = ['zsh', files / (module + '_prep.sh'), pin, 'aligned_workload', tool, compiler]
                if phase == 'parts':
                    args.append('-Parts' if windows else 'parts')
                    if windows:
                        args.extend(('-PartsPython', pinned_python))
                elif windows:
                    args.append('-CheckPartsPython')
                    env['VIRTUAL_ENV'] = str(venv)
                output = run(args)
                group = prepared_group(output)
                groups.append(group)
                self.assertEqual('OpenCV MSBuild logger preflight passed.' in output,
                                 phase == 'measured' and tool == 'msbuild')
                if phase == 'measured' and windows:
                    pinned_python = prepared_parts_python(output)
                    del env['VIRTUAL_ENV']
                    self.assertEqual(Path(pinned_python), expected_python)
                if windows:
                    args = ['pwsh', '-NoProfile', '-File', files / (module + '_run.ps1'), '-OpenCVVersion', pin,
                            '-Commit', pin, '-Group', group['group'], '-Phase', phase, '-Loop', '1']
                else:
                    args = ['zsh', files / (module + '_run.sh'), pin, pin, group['group'], phase, '1']
                receipt = loop_result(run(args))
                raw = root / 'hobl_data' / 'opencv_raw' / group['group']
                self.assertEqual(receipt['status'], 'passed')
                self.assertTrue((raw / f'{phase}_1_check.log').exists())
                if phase == 'parts':
                    self.assertEqual(hashlib.sha256((raw / 'parts_1_actions.json').read_bytes()).hexdigest(),
                                     receipt['parts_sha256'])
                    if windows:
                        cfg = dict(s.split('=', 1) for s in (raw / 'configuration.txt').read_text().splitlines())
                        self.assertEqual(Path(cfg['parts_python']), expected_python)
                else:
                    self.assertNotIn('parts_sha256', receipt)
                    self.assertFalse(any(raw.glob('*_actions.json')))
            self.assertNotEqual(groups[0]['group'], groups[1]['group'])
            self.assertEqual(groups[0]['workload_id'], groups[1]['workload_id'])
