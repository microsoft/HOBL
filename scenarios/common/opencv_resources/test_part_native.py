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


class CompilerCpu(unittest.TestCase):
    def test_isolated_worker_tree_and_exit_status(self):
        # A CPU-bound grandchild's time belongs to its launcher. Another
        # simultaneous launch must not charge that work to a sleeping command.
        with tempfile.TemporaryDirectory(prefix='parts cpu ') as tmp:
            store = Path(tmp)
            env = dict(os.environ, HOBL_OPENCV_PART_EVENTS=tmp)
            if os.name == 'nt':
                env['HOBL_PART_CPU_EXE'] = str(part_build.windows_cpu_launcher(store))
            launch = [sys.executable, str(part_build.HERE / 'part_build.py'), 'action', 'compile', 'test']
            busy = 'import time; start=time.process_time()\nwhile time.process_time()-start<0.45: pass'
            # Keep source, spaces, quotes, and the child's exit code intact.
            cmd = 'import sys,subprocess;sys.exit(subprocess.call([sys.executable,"-S","-c",sys.argv[1]]))'
            with subprocess.Popen([*launch, 'busy.cpp', '--', sys.executable, '-S', '-c', cmd, busy], env=env) as load:
                subprocess.run([*launch, 'sleep.cpp', '--', sys.executable, '-S', '-c',
                                'import time,sys; assert sys.argv[1]==\'a "b" c\'; time.sleep(0.65)', 'a "b" c'],
                               env=env, check=True)
                self.assertEqual(load.wait(), 0)
            failed = subprocess.run([*launch, 'error.cpp', '--', sys.executable, '-S', '-c', 'raise SystemExit(13)'], env=env)
            self.assertEqual(failed.returncode, 13)
            records = [json.loads(p.read_bytes()) for p in store.glob('*.json')]
            cpu = {Path(r['sources'][0]).name: sum(r['cpu'].values()) for r in records}
            self.assertEqual(set(cpu), {'busy.cpp', 'sleep.cpp'})
            self.assertGreaterEqual(cpu['busy.cpp'], 430000)
            self.assertLess(cpu['sleep.cpp'], cpu['busy.cpp'] / 2)

    def test_ambiguous_msbuild_events_are_never_apportioned(self):
        task = dict(task='CL', project='project', role='compile', sources=['x.cpp'], start=0, end=50)
        events = [task.copy(), dict(task, sources=['x.cpp', 'other.cpp']), dict(task, project='unrelated', sources=['z.cpp']),
                  dict(task, task='MASM', sources=['assembler.s'])]
        record = dict(project='project', start=5, end=35, cpu_status='measured', cpu=dict(user_us=100, kernel_us=3))
        part_build.merge_msbuild_cpu(events, [record])
        self.assertTrue(all(e['cpu'] is None for e in events))
        only = task.copy()
        part_build.merge_msbuild_cpu([only], [record, record.copy()])
        self.assertIsNone(only['cpu'])

    @unittest.skipUnless(os.name == 'nt', 'Windows job process accounting')
    def test_live_descendant_is_not_a_completed_tree(self):
        with tempfile.TemporaryDirectory(prefix='parts cpu ') as tmp:
            store = Path(tmp)
            env = dict(os.environ, HOBL_OPENCV_PART_EVENTS=tmp,
                       HOBL_PART_CPU_EXE=str(part_build.windows_cpu_launcher(store)))
            spawn = ('import subprocess,sys; from subprocess import DEVNULL; '
                     'subprocess.Popen([sys.executable,"-S","-c","import time; time.sleep(2)"], '
                     'stdin=DEVNULL, stdout=DEVNULL, stderr=DEVNULL)')
            subprocess.run([sys.executable, str(part_build.HERE / 'part_build.py'), 'action', 'compile',
                            'test', 'x.cpp', '--', sys.executable, '-S', '-c', spawn], env=env, check=True)
            record, = (json.loads(p.read_bytes()) for p in store.glob('*.json'))
            self.assertEqual((record['cpu_status'], record['cpu']), ('live descendants', None))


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
            trace = data.get('file_pass', data)
            measured = [e for e in trace['events'] if e['role'] == 'compile']
            compiled = [e['sources'] for e in measured]
            self.assertCountEqual(compiled, [[str(path)] for path in
                (src / 'first file.cpp', src / 'second.cpp', build / 'generated.cpp', src / 'main.cpp')])
            self.assertEqual(trace['cpu_method'], 'windows-job' if os.name == 'nt' else 'posix-waited-children')
            for e in measured:
                self.assertEqual(e['cpu_status'], 'measured', e)
                self.assertTrue(all(type(e['cpu'][k]) is int and e['cpu'][k] >= 0 for k in ('user_us','kernel_us')), e)
            self.assertGreater(sum(sum(e['cpu'].values()) for e in measured), 0)
            if tool == 'msbuild':
                self.assertNotIn('cpu_method', data)  # native batching/servers are not per-file CPU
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
            tuned = windows and tool == 'msbuild' and compiler == 'msvc'
            if tuned:
                with (origin / 'CMakeLists.txt').open('a') as fixture:
                    fixture.write('''
set_property(TARGET opencv_version PROPERTY VS_PROJECT_IMPORT "${CMAKE_SOURCE_DIR}/tuning.targets")
''')
                (origin / 'tuning.targets').write_text('''<Project xmlns="http://schemas.microsoft.com/developer/msbuild/2003">
  <Target Name="CheckTuning" BeforeTargets="ClCompile">
    <Error Condition="'$(ForceImportBeforeCppTargets)' == '' And '$(MultiProcCL)' != 'true' Or
                      '$(ForceImportBeforeCppTargets)' != '' And '$(MultiProcCL)' != 'false' Or
                      '$(MultiProcMaxCount)' != '$(ExpectedJobs)' Or '$(EnforceProcessCountAcrossBuilds)' != 'true' Or
                      '$(ForceImportBeforeCppTargets)' == '' And '$(EnableClServerMode)' != 'true' Or
                      '$(ForceImportBeforeCppTargets)' != '' And '$(EnableClServerMode)' != 'false'"
           Text="Missing expected CI scheduling properties." />
  </Target>
</Project>
''')
                env['ExpectedJobs'] = run(['pwsh', '-NoProfile', '-Command', '[Environment]::ProcessorCount']).strip()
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
                    if tuned:
                        args.append('-TunedMSBuild')
                else:
                    args = ['zsh', files / (module + '_run.sh'), pin, pin, group['group'], phase, '1']
                receipt = loop_result(run(args))
                raw = root / 'hobl_data' / 'opencv_raw' / group['group']
                self.assertEqual(receipt['status'], 'passed')
                self.assertTrue((raw / f'{phase}_1_check.log').exists())
                if phase == 'parts':
                    archive = (raw / 'parts_1_actions.json').read_bytes()
                    self.assertEqual(hashlib.sha256(archive).hexdigest(), receipt['parts_sha256'])
                    data = json.loads(archive)
                    trace = data.get('file_pass', data)
                    events = [e for e in trace['events'] if e['role'] == 'compile']
                    self.assertCountEqual([tuple(Path(s).name for s in e['sources']) for e in events],
                                          [('a.cpp',), ('b.cpp',), ('main.c',)])
                    self.assertTrue(all(e['cpu_status'] == 'measured' and
                                        all(type(e['cpu'][k]) is int and e['cpu'][k] >= 0
                                            for k in ('user_us', 'kernel_us')) for e in events))
                    self.assertEqual(trace['cpu_method'], 'windows-job' if windows else 'posix-waited-children')
                    if tuned:
                        self.assertIn(['a.cpp', 'b.cpp'],
                                      [sorted(Path(s).name for s in e['sources']) for e in data['events']
                                       if e['role'] == 'compile'])
                    if windows:
                        cfg = dict(s.split('=', 1) for s in (raw / 'configuration.txt').read_text().splitlines())
                        self.assertEqual(Path(cfg['parts_python']), expected_python)
                else:
                    self.assertNotIn('parts_sha256', receipt)
                    self.assertFalse(any(raw.glob('*_actions.json')))
            self.assertNotEqual(groups[0]['group'], groups[1]['group'])
            self.assertEqual(groups[0]['workload_id'], groups[1]['workload_id'])
