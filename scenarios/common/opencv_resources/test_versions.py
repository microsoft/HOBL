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
    def assert_msvc_link_evidence(self, raw, phase, ninja=False):
        output = (raw / f'{phase}_1_build.log').read_text(encoding='utf-8-sig').lower()
        links = [line for line in output.splitlines() if 'link.exe' in line and '/out:' in line and 'vs_link_' not in line]
        for target, ltcg in [('opencv_world.dll', True), ('opencv_version.exe', False)]:
            command, = [line for line in links if target in line]
            self.assertEqual('/ltcg' in command.split(), ltcg, command)
        if ninja:
            self.assertIn('@', links[0])
            responses = (raw / f'{phase}_1_link_responses.log').read_text(encoding='utf-8-sig').lower()
            self.assertIn('world.c.obj', responses)
            self.assertNotIn('[response contents unavailable]', responses)

    @unittest.skipUnless(shutil.which('cmake'), 'CMake required')
    def test_scoped_recipe_and_resolved_inventory(self):
        recipe = Path(__file__).with_name('recipes.cmake').resolve()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('core', 'dnn', 'video'):
                mod = root / 'modules' / name
                mod.mkdir(parents=True)
                (mod / 'CMakeLists.txt').touch()
            script = root / 'check.cmake'
            script.write_text('cmake_minimum_required(VERSION 3.24)\n'
                              'set(src "${CMAKE_CURRENT_LIST_DIR}")\ninclude("${RECIPE}")\n'
                              'list(JOIN options "\\n" args)\nmessage("${args}")\n'
                              'hobl_verify_modules("${RESOLVED}")\n')

            def options(selection, resolved, error=None):
                p = subprocess.run(['cmake', f'-DRECIPE={recipe}', '-DBUILD_CONFIG=aligned_workload',
                                    f'-DMODULE_SELECTION={selection}', f'-DRESOLVED={resolved}',
                                    '-P', str(script)], capture_output=True, text=True)
                if error:
                    self.assertNotEqual(p.returncode, 0)
                    self.assertIn(error, p.stderr)
                else:
                    self.assertEqual(p.returncode, 0, p.stderr)
                return p.stderr.splitlines()

            baseline, = [s for s in options('', '') if s.startswith('-DBUILD_LIST=')]
            self.assertIn('-DBUILD_LIST=dnn', options('dnn', 'opencv_core;opencv_dnn;opencv_world'))
            self.assertIn('-DBUILD_opencv_dnn:BOOL=OFF', options('-dnn', 'opencv_core;opencv_world'))
            self.assertIn('-DBUILD_LIST=dnn,video', options('dnn,video', 'opencv_core;opencv_dnn;opencv_video;opencv_world'))
            without = options('-dnn,-video', 'opencv_core;opencv_world')
            self.assertIn(','.join(n for n in baseline.split(',') if n not in ('dnn', 'video')), without)
            self.assertIn('-DBUILD_opencv_dnn:BOOL=OFF', without)
            self.assertIn('-DBUILD_opencv_video:BOOL=OFF', without)
            options('dnn,video', 'opencv_core;opencv_video', 'did not configure requested module')
            options('-dnn,-video', 'opencv_dnn;opencv_world', 'configured excluded module')
            options('typo', '', 'Unknown aligned OpenCV module')
            options('-calib3d', '', 'Unknown aligned OpenCV module')  # absent in this revision
            options('-core', '', 'Cannot exclude core')

    @unittest.skipUnless(shutil.which('cmake'), 'CMake required')
    def test_aligned_features_require_both_backends_and_one_version_app(self):
        resources = Path(__file__).parent.resolve()
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp)
            (src / 'options.cmake').write_text('set(CMAKE_HOST_WIN32 "${WIN}")\nset(CMAKE_HOST_APPLE "${MAC}")\n'
                                               'include("${RECIPE}")\nlist(JOIN options "\\n" args)\nmessage("${args}")\n')
            (src / 'CMakeLists.txt').write_text('''cmake_minimum_required(VERSION 3.24)
project(OpenCV NONE)
set(WIN32 "${WIN}")
set(OpenCV_SOURCE_DIR "${CMAKE_CURRENT_SOURCE_DIR}")
function(ocv_add_application target)
  add_custom_target(${target})
endfunction()
if(WITH_OPENEXR AND NOT DROP_EXR)
  set(HAVE_OPENEXR YES)
  add_library(OpenEXR::OpenEXR INTERFACE IMPORTED)
endif()
if(WITH_OBSENSOR AND NOT DROP_CAMERA)
  add_library(ocv.3rdparty.obsensor INTERFACE)
  if(OBSENSOR_USE_ORBBEC_SDK)
    set(transport HAVE_OBSENSOR_ORBBEC_SDK)
  else()
    set(transport HAVE_OBSENSOR_MSMF)
  endif()
  target_compile_definitions(ocv.3rdparty.obsensor INTERFACE HAVE_OBSENSOR ${transport})
endif()
if(NOT DEFINED BUILD_APPS_LIST OR "version" IN_LIST BUILD_APPS_LIST)
  ocv_add_application(opencv_version)
  if(WIN32)
    ocv_add_application(opencv_version_win32)
  endif()
endif()
if(OPENCV_CMAKE_HOOKS_DIR)
  include("${OPENCV_CMAKE_HOOKS_DIR}/PRE_FINALIZE.cmake")
endif()
foreach(t opencv_version opencv_version_win32)
  if(TARGET ${t})
    file(APPEND "${CMAKE_BINARY_DIR}/products" "${t}\\n")
  endif()
endforeach()
''')
            for win, config, missing in ((True, 'aligned_workload', ''), (False, 'aligned_workload', ''),
                                         (True, 'legacy', ''), (True, 'aligned_workload', 'EXR'),
                                         (False, 'aligned_workload', 'CAMERA')):
                with self.subTest(win=win, config=config, missing=missing):
                    build = src / f'{win}-{config}-{missing}'
                    options = subprocess.run(['cmake', f'-DRECIPE={resources / "recipes.cmake"}', f'-DBUILD_CONFIG={config}',
                                              f'-DWIN={int(win)}', f'-DMAC={int(not win)}', '-P', str(src / 'options.cmake')],
                                             check=True, capture_output=True, text=True)
                    args = [f'-DDROP_{missing}=ON'] if missing else []
                    result = subprocess.run(['cmake', '-S', str(src), '-B', str(build), f'-DWIN={int(win)}',
                                             *options.stderr.splitlines(), *args], capture_output=True, text=True)
                    if missing:
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn('OpenEXR 3 codec' if missing == 'EXR' else 'Orbbec video backend', result.stderr)
                    else:
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual((build / 'products').read_text().splitlines(),
                                         ['opencv_version', 'opencv_version_win32'] if config == 'legacy' else ['opencv_version'])

    @unittest.skipUnless(shutil.which('cmake'), 'CMake required')
    def test_aligned_recipe_with_an_available_sdk(self):
        recipe = Path(__file__).with_name('recipes.cmake').resolve()
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp)
            (src / 'options.cmake').write_text('set(CMAKE_HOST_WIN32 "${WIN}")\nset(CMAKE_HOST_APPLE "${MAC}")\n'
                                               'include("${RECIPE}")\nlist(JOIN options "\\n" args)\nmessage("${args}")\n')
            (src / 'FindOpenCL.cmake').write_text('set(OpenCL_FOUND TRUE)\n')
            (src / 'CMakeLists.txt').write_text('''cmake_minimum_required(VERSION 3.24)
project(samples NONE)
list(PREPEND CMAKE_MODULE_PATH "${CMAKE_CURRENT_SOURCE_DIR}")
option(WITH_KLEIDICV "Available ARM HAL fixture" ON)
if(WITH_KLEIDICV)
  add_custom_target(kleidicv)
endif()
if(BUILD_EXAMPLES)
  add_custom_target(example_cpp)
  find_package(OpenCL 1.2 QUIET)
  if(OpenCL_FOUND)
    add_custom_target(example_opencl)
  endif()
endif()
get_property(products DIRECTORY PROPERTY BUILDSYSTEM_TARGETS)
file(WRITE "${CMAKE_BINARY_DIR}/products" "${products}")
''')
            for win, config, expected in ((True, 'aligned_workload', {'example_cpp'}),
                                          (False, 'aligned_workload', {'example_cpp'}),
                                          (False, 'legacy', {'example_cpp', 'example_opencl', 'kleidicv'})):
                build = src / f'{win}-{config}'
                options = subprocess.run(['cmake', f'-DRECIPE={recipe}', f'-DBUILD_CONFIG={config}',
                                          f'-DWIN={int(win)}', f'-DMAC={int(not win)}',
                                          '-P', str(src / 'options.cmake')], check=True, capture_output=True, text=True)
                subprocess.run(['cmake', '-S', str(src), '-B', str(build), *options.stderr.splitlines()],
                               check=True, capture_output=True)
                self.assertEqual(set((build / 'products').read_text().split(';')), expected)

    @unittest.skipUnless(shutil.which('cmake'), 'CMake required')
    def test_arm64_clang_options_are_source_scoped(self):
        hook = Path(__file__).with_name('arm64-clang-cl.cmake').resolve()
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp)
            (src / 'CMakeLists.txt').write_text('''cmake_minimum_required(VERSION 3.24)
project(OpenCV NONE)
add_subdirectory(core)
add_subdirectory(proto)
add_subdirectory(dnn)
add_library(libharfbuzz OBJECT EXCLUDE_FROM_ALL dummy.cpp)
set_target_properties(libharfbuzz PROPERTIES LINKER_LANGUAGE CXX)
function(record_options)
  foreach(entry IN ITEMS "core;modules/core/src/softfloat.cpp" "proto;3rdparty/protobuf/src/google/protobuf/wire_format.cc"
                         "dnn;modules/dnn/misc/onnx/opencv-onnx.pb.cc" "core;modules/core/src/plain.cpp")
    list(GET entry 0 dir)
    list(GET entry 1 unit)
    get_property(opts SOURCE "${CMAKE_SOURCE_DIR}/${unit}" DIRECTORY "${dir}" PROPERTY COMPILE_OPTIONS)
    file(APPEND "${CMAKE_BINARY_DIR}/options.txt" "${opts}\\n")
  endforeach()
  get_property(hb TARGET libharfbuzz PROPERTY COMPILE_DEFINITIONS)
  file(APPEND "${CMAKE_BINARY_DIR}/options.txt" "${hb}\\n")
endfunction()
cmake_language(DEFER CALL record_options)
''')
            for directory, target in [('core', 'opencv_core'), ('proto', 'libprotobuf'), ('dnn', 'opencv_dnn')]:
                (src / directory).mkdir()
                (src / directory / 'CMakeLists.txt').write_text(f'add_custom_target({target})\n')
            (src / 'dummy.cpp').touch()
            for version, selected in (('23.1.6', False), ('24.0.0', True), ('24.0.0', False), ('19.1.5', False)):
                build = src / f'{version}-{selected}'
                subprocess.run(['cmake', '-S', str(src), '-B', str(build),
                               f'-DHOBL_SELECTED_LLVM={int(selected)}',
                               f'-DCMAKE_CXX_COMPILER_VERSION={version}', f'-DCMAKE_PROJECT_OpenCV_INCLUDE={hook}'],
                               check=True, stdout=subprocess.PIPE)
                jump_options = {'23.1.6': '/clang:-mllvm;/clang:-aarch64-enable-compress-jump-tables=false',
                               '24.0.0': '/clang:-fno-jump-tables' if selected else ''}.get(version, '')
                hb = 'HB_NO_PRAGMA_GCC_DIAGNOSTIC_ERROR' if selected and version == '24.0.0' else ''
                self.assertEqual((build / 'options.txt').read_text().splitlines(),
                                 ['/clang:-fno-delayed-template-parsing', jump_options, jump_options, '', hb])

    def test_selection(self):
        self.assertEqual(selected_versions('both'), ('4.x', '5.x'))
        self.assertEqual(selected_versions('4.10'), ('4.10.0',))
        with self.assertRaises(ValueError):
            selected_versions('../4.x')

    @unittest.skipUnless(os.name == 'nt' and shutil.which('pwsh'), 'Windows DUT required')
    def test_selected_package_receipt_detects_changes_before_build(self):
        helper = (Path(__file__).resolve().parents[2] /
                  'windows/opencv_build/opencv_build_resources/Get-OpenCvLlvmIdentity.ps1')
        # A two-query fixture driver, not a compiler or a timing test.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'fixture package'
            bin_dir = root / 'bin'
            driver = bin_dir / 'clang-cl.exe'
            bin_dir.mkdir(parents=True)
            resource = root / 'lib/clang/24/include'
            resource.mkdir(parents=True)
            header = resource / 'stddef.h'
            header.write_text('fixture')
            for name in ('lld-link.exe', 'llvm-lib.exe'):
                (bin_dir / name).write_bytes(name.encode())
            source = root / 'probe.cs'
            source.write_text('''using System;
using System.IO;
class Probe {
    static int Main(string[] args) {
        if (args.Length != 1) return 1;
        if (args[0] == "--version") Console.WriteLine("clang version 24.0.0git (" + new string('a', 40) + ")");
        else if (args[0] == "/clang:-print-resource-dir") Console.WriteLine(Path.GetFullPath(
            Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "..", "lib", "clang", "24")));
        else return 1;
        return 0;
    }
}
''')
            csc = Path(os.environ['SystemRoot']) / 'Microsoft.NET/Framework/v4.0.30319/csc.exe'
            subprocess.run([str(csc), '/nologo', '/target:exe', '/out:' + str(driver), str(source)], check=True)
            receipt = root / 'observed.json'
            sha = hashlib.sha256(driver.read_bytes()).hexdigest()
            cmd = ['pwsh', '-NoProfile', '-File', str(helper), '-Driver', str(driver), '-ExpectedHash', sha,
                   '-BuildTool', 'msbuild', '-Receipt', str(receipt)]
            create = ['-WriteReceipt', '-CVersion', '24.0.0', '-CxxVersion', '24.0.0']
            def invoke(extra=(), error=None):
                p = subprocess.run(cmd + list(extra), text=True, errors='replace', capture_output=True)
                self.assertEqual(p.returncode == 0, error is None, p.stdout + p.stderr)
                if error:
                    self.assertIn(error, p.stderr)
            invoke(create)
            self.assertIsNone(json.loads(receipt.read_text(encoding='utf-8-sig'))['provenance'])
            manifest = dict(revision='a'*40, packageSha256='b'*64, clangClSha256=sha, buildConfig='PGO-only')
            meta = root / '.hobl-llvm-package.json'
            meta.write_text(json.dumps(manifest))
            invoke(create)
            verified = json.loads(receipt.read_text(encoding='utf-8-sig'))
            self.assertEqual(verified['provenance']['buildConfig'], 'PGO-only')
            self.assertEqual(verified['driver']['sha256'], sha)
            self.assertEqual(Path(verified['builtin_header']['path']), header)
            invoke()
            invoke([*create[:-1], '23.1.6'], 'CMake configured')
            meta.write_text(json.dumps({**manifest, 'revision': 'c'*40}))
            invoke(error='provenance does not match')
            meta.write_text(json.dumps(manifest))
            (bin_dir / 'lld-link.exe').write_bytes(b'different linker')
            invoke(error='changed since prep')
            driver.write_bytes(b'changed; never execute this file')
            invoke(error='Pinned clang-cl changed since prep')

    @unittest.skipUnless(os.name == 'nt' and shutil.which('pwsh'), 'Windows PowerShell DUT required')
    def test_build_storage_preserves_unavailable_paths(self):
        helper = (Path(__file__).resolve().parents[2] / 'windows/opencv_build/opencv_build_resources'
                  / 'Get-OpenCvBuildStorage.ps1')
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, STORAGE_SCRIPT=str(helper), TEST_DIR=tmp)
            cmd = ("$env:TEMP=$env:TEST_DIR; $env:TMP=Join-Path $env:TEST_DIR 'not created'; "
                   "$env:TMPDIR=$env:TEST_DIR; $env:VCPKG_DOWNLOADS='inherited'; "
                   "$ws = & (Join-Path (Split-Path $env:STORAGE_SCRIPT) 'Get-OpenCvWorkspace.ps1') "
                   "-OpenCVVersion 4.x -BuildConfig aligned_workload -ApplyProcessStorage; "
                   "if ($env:VCPKG_DOWNLOADS -ne 'inherited') { throw 'Changed default cache' }; "
                   '& $env:STORAGE_SCRIPT -Source $env:TEST_DIR -Build $env:TEST_DIR '
                   '-Workspace $ws | ConvertTo-Json -Depth 6')
            output = subprocess.check_output(['pwsh', '-NoProfile', '-Command', cmd], env=env)
            storage = json.loads(output)
            self.assertEqual(storage['requested_workspace'], 'default')
            self.assertEqual(storage['storage_policy'], 'inherited')
            self.assertIsNone(storage['requested_volume_id'])
            paths = storage['paths']
            self.assertEqual(paths['TEMP']['path'], tmp)
            self.assertEqual(paths['TMPDIR']['path'], tmp)
            self.assertEqual(paths['TMP']['path'], str(Path(tmp) / 'not created'))
            self.assertIsNone(paths['TMP']['volume_id'])
            self.assertTrue(paths['TMP']['unavailable_reason'])
            for key in ('source', 'build', 'TEMP'):
                self.assertIn(paths[key]['volume_id'], storage['volumes'])
            self.assertEqual(len({paths[key]['volume_id'] for key in ('source', 'build', 'TEMP', 'TMPDIR')}), 1)

    @unittest.skipUnless(os.name == 'nt' or platform.system() == 'Darwin', 'Windows or macOS DUT tools required')
    def test_fetch_configure_and_replay(self):
        self._fetch_configure_and_replay()

    @unittest.skipUnless(os.name == 'nt' or platform.system() == 'Darwin', 'Windows or macOS DUT tools required')
    def test_scoped_ninja_release(self):
        self._fetch_configure_and_replay(scoped=True)

    @unittest.skipUnless(os.name == 'nt' and shutil.which('pwsh') and shutil.which('cmake'), 'Windows DUT tools required')
    def test_tuned_msbuild_release(self):
        self._fetch_configure_and_replay(scheduling='msvc')

    @unittest.skipUnless(os.name == 'nt' and all(shutil.which(t) for t in ('pwsh', 'cmake', 'clang-cl')),
                         'Windows LLVM and VS ClangCL tools required')
    def test_tuned_clangcl_release(self):
        self._fetch_configure_and_replay(scheduling='clang-cl')

    @unittest.skipUnless(os.name == 'nt' and all(shutil.which(t) for t in ('pwsh', 'cmake', 'clang-cl')),
                         'Windows LLVM and VS ClangCL tools required')
    def test_tuned_selected_clangcl_release(self):
        llvm = Path(shutil.which('clang-cl')).resolve().parent.parent
        self._fetch_configure_and_replay(scheduling='clang-cl', selected_root=llvm)

    def _fetch_configure_and_replay(self, scheduling=None, selected_root=None, scoped=False):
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
            pin = Path(__file__).with_name('openexr-vcpkg-revision.txt')
            shutil.copyfile(pin, resources / pin.name)
            # The replay fixture stays offline and exercises the controller, not dependency installation.
            (resources / 'openexr-dependency.cmake').write_text(
                'function(hobl_prepare_openexr output)\n'
                '  file(STRINGS "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/openexr-vcpkg-revision.txt" pin)\n'
                '  set(root "${WORK_ROOT}/deps/vcpkg-${pin}")\n'
                '  set(prefix "${root}/installed/${ARCH}-windows-static-md")\n'
                '  file(MAKE_DIRECTORY "${prefix}/share/openexr" "${root}/packages" "${root}/buildtrees")\n'
                '  set(${output} "${prefix}" PARENT_SCOPE)\nendfunction()\n')
            scenario = Path(__file__).resolve().parents[2] / ('windows' if win else 'macos') / module
            shutil.copytree(scenario / resources.name, resources, dirs_exist_ok=True)
            url = 'https://github.com/opencv/opencv.git'
            env = dict(os.environ, GIT_CONFIG_GLOBAL=str(root / 'gitconfig'), GIT_CONFIG_NOSYSTEM='1',
                       GIT_ALLOW_PROTOCOL='file')

            def run(*cmd, check=True, **extra_env):
                return subprocess.run(cmd, cwd=origin, env={**env, **extra_env}, capture_output=True,
                                      text=True, errors='replace', check=check)

            def prep(version, tool=None, compiler=None, recipe=None, success=True, volume=None, extra_env=None,
                     llvm_root=None, modules=None):
                if win:
                    cmd = [shutil.which('pwsh'), '-NoProfile', '-File', resources / (module + '_prep.ps1'),
                           '-OpenCVVersion', version]
                    for flag, value in (('-BuildTool', tool), ('-Compiler', compiler), ('-BuildConfig', recipe),
                                        ('-WorkspaceVolume', volume), ('-LlvmRoot', llvm_root)):
                        if value is not None:
                            cmd.extend((flag, value))
                    if modules:
                        cmd.append('-Modules:' + modules)
                else:
                    cmd = ['zsh', resources / (module + '_prep.sh'), version, recipe or 'aligned_workload', tool or 'ninja',
                           compiler or 'apple-clang']
                    if modules:
                        cmd.extend(('OFF', modules))
                p = run(*cmd, check=False, **(extra_env or {}))
                self.assertEqual(p.returncode == 0, success, p.stdout + p.stderr)
                if success:
                    return prepared_group(p.stdout, pinned_llvm=llvm_root is not None)
                self.assertNotIn('HOBL_OPENCV_COMMIT=', p.stdout)
                return p.stdout + p.stderr

            run('git', 'config', '--global', f'url.{origin.as_uri()}.insteadOf', url)
            run('git', 'init', '-b', '4.x')
            run('git', 'config', 'user.name', 'Fixture')
            run('git', 'config', 'user.email', 'fixture@example.invalid')
            (origin / 'CMakeLists.txt').write_text(
                'cmake_minimum_required(VERSION 3.24)\nproject(fixture C CXX)\n'
                'set(CMAKE_RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/bin")\n'
                'if(BUILD_opencv_world)\n'
                '  add_library(opencv_world SHARED world.c)\nendif()\n'
                'if(BUILD_EXAMPLES)\n'
                '  add_executable(example_cpp_fixture version.c)\n'
                '  if(TARGET opencv_world)\n    target_link_libraries(example_cpp_fixture PRIVATE opencv_world)\n  endif()\nendif()\n'
                'if(WIN32 AND CMAKE_C_COMPILER_ID STREQUAL "Clang" AND CMAKE_C_COMPILER_ARCHITECTURE_ID STREQUAL "x64")\n'
                '  add_subdirectory(webp)\nendif()\n'
                'set(late "${CMAKE_BINARY_DIR}/generated.cpp")\n'
                'add_custom_command(OUTPUT "${late}" COMMAND "${CMAKE_COMMAND}" -E copy '
                '"${CMAKE_SOURCE_DIR}/template.in" "${late}" DEPENDS template.in)\n'
                'set_source_files_properties("${late}" PROPERTIES COMPILE_DEFINITIONS FIXTURE_DISPATCH=1)\n'
                'add_executable(opencv_version version.c "${late}")\ninstall(TARGETS opencv_version DESTINATION bin)\n')
            (origin / 'template.in').write_bytes(b'int generated_function() { return 1; }\n')
            export = '__declspec(dllexport) ' if win else ''
            (origin / 'world.c').write_text(export + 'int fixture_value(void) { return 1; }\n')
            dsp = origin / 'webp/src/dsp'
            dsp.mkdir(parents=True)
            (origin / 'webp/CMakeLists.txt').write_text(
                'project(libwebp C)\nadd_library(libwebp STATIC src/dsp/pixels_sse41.c src/dsp/pixels_avx2.c src/dsp/plain.c)\n')
            (dsp / 'pixels_sse41.c').write_text('#include <smmintrin.h>\n__m128i mix(__m128i a, __m128i b) { return _mm_blend_epi16(a,b,85); }\n')
            (dsp / 'pixels_avx2.c').write_text('#include <immintrin.h>\n__m256i add(__m256i a, __m256i b) { return _mm256_add_epi8(a,b); }\n')
            (dsp / 'plain.c').write_text('int plain(void) { return 1; }\n')
            (origin / 'version.c').write_text('#include <stdlib.h>\nint main(void) { return getenv("HOBL_FIXTURE_BAD_PRODUCT") != NULL; }\n')
            if win and (scoped or scheduling == 'msvc'):
                # Positive DLL and negative executable in the same real Release build.
                with (origin / 'CMakeLists.txt').open('a') as f:
                    f.write('target_compile_options(opencv_world PRIVATE /GL)\n'
                            'target_link_options(opencv_world PRIVATE /LTCG)\n')
                if scoped:
                    env['CMAKE_NINJA_FORCE_RESPONSE_FILE'] = '1'
            if scoped:
                for name in ('dnn', 'video', 'photo'):
                    sub = origin / 'modules' / name
                    sub.mkdir(parents=True)
                    (sub / 'CMakeLists.txt').write_text(f'target_sources(opencv_world PRIVATE {name}.c)\n')
                    (sub / (name + '.c')).write_text(f'int fixture_{name}(void) {{ return 1; }}\n')
                with (origin / 'CMakeLists.txt').open('a') as f:
                    f.write('string(REPLACE "," ";" selected "${BUILD_LIST}")\n'
                            'set(built opencv_core opencv_world)\nforeach(m IN ITEMS dnn video photo)\n'
                            '  option(BUILD_opencv_${m} "" ON)\n'
                            '  if(m IN_LIST selected AND BUILD_opencv_${m})\n'
                            '    add_subdirectory(modules/${m})\n    list(APPEND built opencv_${m})\n'
                            '  endif()\nendforeach()\nset(OPENCV_MODULES_BUILD "${built}" CACHE INTERNAL "")\n')
            if win:
                # Short in the fixture origin, longer than 260 characters in a full-SHA scenario checkout.
                pin_root = resources.parent / 'opencv_build_work' / ('a' * 40) / 'src'
                long_name = 'input-' + 'x' * max(1, 260 - len(str(pin_root))) + '.txt'
                (origin / long_name).write_bytes(b'fixture\n')
            run('git', 'add', '.')
            run('git', 'commit', '-m', 'release')
            original = run('git', 'rev-parse', 'HEAD').stdout.strip()
            run('git', 'tag', '-a', '4.10.0', '-m', 'annotated')
            run('git', 'branch', '5.x')

            if scoped:
                ids = set()
                for selection, expected in ((None, {'dnn', 'video', 'photo'}), ('dnn,video', {'dnn', 'video'}),
                                            ('-dnn,-video', {'photo'})):
                    grp = prep(original, 'ninja', 'msvc' if win else 'apple-clang', modules=selection)
                    ids.add(grp['group'])
                    raw = root / 'hobl_data' / 'opencv_raw' / grp['group']
                    self.assertEqual(set((raw / 'modules.txt').read_text().splitlines()),
                                     {'opencv_' + m for m in expected | {'core', 'world'}})
                    if win:
                        cmd = ['pwsh', '-NoProfile', '-File', resources / (module + '_run.ps1'),
                               '-OpenCVVersion', original, '-Commit', original, '-Group', grp['group'],
                               '-Phase', 'measured', '-Loop', '1']
                    else:
                        cmd = ['zsh', resources / (module + '_run.sh'), original, original, grp['group'], 'measured', '1']
                    self.assertEqual(loop_result(run(*cmd).stdout)['status'], 'passed')
                    if win:
                       self.assert_msvc_link_evidence(raw, 'measured', ninja=True)
                self.assertEqual(len(ids), 3)
                return

            if scheduling:
                group = prep(original, 'msbuild', scheduling, 'aligned_workload', llvm_root=selected_root)
                n = str(group['parallel_jobs'])
                build = resources.parent / 'opencv_build_work' / ('b-' + group['group'])
                witness = build / 'scheduling.txt'
                (build / 'Directory.Build.targets').write_text('''<Project>
  <Target Name="RecordScheduling" BeforeTargets="ClCompile" Condition="'$(MSBuildProjectName)' == 'opencv_version'">
    <WriteLinesToFile File="$(MSBuildProjectDirectory)/scheduling.txt" Overwrite="true"
      Lines="$(MultiProcCL)|$(MultiProcMaxCount)|$(EnforceProcessCountAcrossBuilds)|$(EnableClServerMode)" />
  </Target>
</Project>''')
                base_args = ['--build', '.', '--config', 'Release', '--parallel', n]
                props = ['/p:MultiProcCL=true', f'/p:MultiProcMaxCount={n}',
                         '/p:EnforceProcessCountAcrossBuilds=true']
                if scheduling == 'msvc':
                    props.append('/p:EnableClServerMode=true')
                package_args = []
                if selected_root is not None:
                    bin_dir = selected_root / 'bin'
                    version = '.'.join(group['cxx_compiler'].split()[1].split('.')[:3])
                    package_args = [f'/p:LLVMInstallDir={selected_root}', f'/p:LLVMToolsVersion={version}',
                                    f'/p:CLToolPath={bin_dir}', '/p:CLToolExe=clang-cl.exe',
                                    f'/p:LinkToolPath={bin_dir}', '/p:LinkToolExe=lld-link.exe',
                                    f'/p:LibToolPath={bin_dir}', '/p:LibToolExe=llvm-lib.exe']
                for phase, on in (('warmup', False), ('warmup', True), ('measured', True), ('measured', False)):
                    witness.unlink(missing_ok=True)
                    result = run('pwsh', '-NoProfile', '-File', resources / (module + '_run.ps1'),
                                 '-OpenCVVersion', original, '-Commit', original, '-Group', group['group'],
                                 '-Phase', phase, '-Loop', '1', *(['-TunedMSBuild'] if on else []),
                                 *(['-ExpectedClangHash', group['clang_cl_sha256']] if selected_root else []))
                    self.assertEqual(loop_result(result.stdout)['status'], 'passed')
                    raw = root / 'hobl_data' / 'opencv_raw' / group['group']
                    lines = (raw / f'{phase}_1_run.log').read_text(encoding='utf-8-sig').splitlines()
                    command, = [json.loads(line.split('=', 1)[1]) for line in lines if line.startswith('HOBL_OPENCV_BUILD_COMMAND=')]
                    self.assertEqual(Path(command.pop('executable')), Path(group['cmake_executable']))
                    native = (props if on else []) + (['/clp:ShowCommandLine'] if scheduling == 'msvc' else []) + package_args
                    self.assertEqual(command, dict(tuned_msbuild=on, parallel_jobs=n,
                                                   arguments=base_args + (['--'] + native if native else [])))
                    values = witness.read_text(encoding='utf-8-sig').strip()
                    if scheduling == 'msvc':
                        self.assert_msvc_link_evidence(raw, phase)
                    if on:
                        server = 'true' if scheduling == 'msvc' else defaults.rsplit('|', 1)[-1]
                        self.assertEqual(values, f'true|{n}|true|{server}')
                    elif phase == 'warmup':
                        defaults = values
                    else:
                        self.assertEqual(values, defaults)
                return

            self.assertEqual([prep(v)['opencv_commit'] for v in selected_versions('both')], [original, original])
            run('git', 'commit', '--allow-empty', '-m', 'new tip')
            updated = run('git', 'rev-parse', 'HEAD').stdout.strip()
            work = resources.parent / 'opencv_build_work'
            self.assertEqual(prep('4.x')['opencv_commit'], updated)
            self.assertEqual(prep(selected_versions('4.10')[0])['opencv_commit'], original)
            primary = prep(original)
            self.assertEqual(primary['opencv_commit'], original)
            if win:
                run('git', '-c', 'core.longpaths=true', '-C', work / original / 'src', 'diff-files', '--quiet', '--', long_name)
            self.assertFalse((work / ('b-' + primary['group']) / 'generated.cpp').exists())
            prep('99.99.0', success=False)

            other_tool = 'msbuild' if win else 'make'
            other_compiler = 'msvc' if win else 'apple-clang'
            baseline = prep(original, other_tool, other_compiler)
            legacy = prep(original, other_tool, other_compiler, 'legacy')
            self.assertEqual(len({g['group'] for g in (primary, baseline, legacy)}), 3)
            for g, world, examples in ((primary, True, True), (legacy, win, not win)):
                raw = root / 'hobl_data' / 'opencv_raw' / g['group']
                targets = (raw / 'targets.txt').read_text().splitlines()
                self.assertEqual('SHARED_LIBRARY opencv_world' in targets, world)
                self.assertEqual('EXECUTABLE example_cpp_fixture' in targets, examples)
            prep(original, 'unavailable', success=False)
            builds = [primary, baseline]
            if win:
                # Specify only one switch: the complementary platform default must remain active.
                chains = root / 'hobl_data' / 'opencv_raw' / primary['group'] / 'toolchains.json'
                clang = next(Path(t['compiler']['path']) for t in json.loads(chains.read_bytes())['toolchains'] if t['language'] == 'CXX')
                minimal_path = str(Path(os.environ['SystemRoot']) / 'System32')
                prep_path = minimal_path + os.pathsep + str(Path(primary['cmake_executable']).parent)
                builds += [prep(original, compiler='msvc'),
                           prep(original, tool='msbuild', extra_env={'PATH': prep_path, 'LLVMInstallDir': str(clang.parent.parent)})]
                self.assertEqual(len({g['group'] for g in builds}), 4)
                self.assertIn('Missing pinned compiler', prep(original, llvm_root=root / 'absent', success=False))
                pinned_groups = {}
                for tool in ('ninja', 'msbuild'):
                    pinned = prep(original, tool=tool, llvm_root=clang.parent.parent)
                    self.assertNotIn(pinned['group'], {g['group'] for g in builds})
                    self.assertEqual(pinned['clang_cl_sha256'], hashlib.sha256(clang.read_bytes()).hexdigest())
                    pinned_groups[pinned['group']] = tool
                    builds.append(pinned)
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
                    if g['group'] in pinned_groups:
                        cmd.extend(('-ExpectedClangHash', g['clang_cl_sha256']))
                        wrong = run(*cmd[:-1], '0' * 64, check=False)
                        self.assertNotEqual(wrong.returncode, 0)
                        self.assertIn('pinned compiler receipt', wrong.stderr)
                else:
                    cmd = ['zsh', resources / (module + '_run.sh'), original, original, g['group'], 'measured', '1']
                if win:
                    # A second RPC need not inherit the process PATH or ClangCL properties from prep.
                    p = run(shutil.which('pwsh'), *cmd[1:], check=False, PATH=minimal_path,
                            LLVMInstallDir='', LLVMToolsVersion='', VCTargetsPath='')
                else:
                    p = run(*cmd, check=False)
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                self.assertEqual(loop_result(p.stdout)['status'], 'passed')
                logs = root / 'hobl_data' / 'opencv_raw' / g['group']
                self.assertTrue((logs / 'measured_1_check.log').is_file())
                if win:
                    if g['group'] in pinned_groups:
                        receipt = json.loads((logs / 'llvm-package.json').read_text(encoding='utf-8-sig'))
                        self.assertEqual(Path(receipt['driver']['path']), clang)
                        self.assertEqual(receipt['driver']['sha256'], g['clang_cl_sha256'])
                        if pinned_groups[g['group']] == 'msbuild':
                            for name, tool in (('linker', 'lld-link.exe'), ('librarian', 'llvm-lib.exe')):
                                self.assertEqual(Path(receipt[name]['path']), clang.with_name(tool))
                            record, = (json.loads(s.split('=', 1)[1]) for s in
                                       (logs / 'measured_1_run.log').read_text(encoding='utf-8-sig').splitlines()
                                       if s.startswith('HOBL_OPENCV_BUILD_COMMAND='))
                            self.assertIn('/p:LinkToolExe=lld-link.exe', record['arguments'])
                            self.assertFalse(any('MultiProc' in a for a in record['arguments']))
                    storage = json.loads((logs / 'measured_1_build_storage.json').read_text(encoding='utf-8-sig'))
                    explicit = fs in ('NTFS', 'ReFS') and g == placed
                    self.assertEqual(storage['requested_workspace'], volume if explicit else 'default')
                    for key in ('source', 'build', 'TEMP', 'TMP'):
                        path = storage['paths'][key]
                        self.assertTrue(Path(path['path']).is_dir())
                        observed = storage['volumes'][path['volume_id']]
                        self.assertTrue(observed['filesystem'])
                        trust = observed['dev_drive']
                        self.assertIn(trust['state'], ('trusted', 'untrusted', 'not_dev_drive', 'unknown'))
                        if trust['state'] == 'unknown':
                            self.assertTrue(trust['detail'])
                    if explicit:
                        self.assertEqual(storage['volumes'][storage['paths']['build']['volume_id']]['filesystem'], fs)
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
                    if win and g['architecture'] == 'x64':
                        plain = opts['STATIC_LIBRARY libwebp', 'source/webp/src/dsp/plain.c', 'C']
                        self.assertFalse(any('/clang:-msse4.1' in ' '.join(flags) or '/clang:-mavx2' in ' '.join(flags)
                                             for flags, _ in plain))
                    if win:
                        config_file = logs / 'configuration.txt'
                        original_config = config_file.read_bytes()
                        try:
                            config_file.write_text('\n'.join('cmake_executable=' + str(root / 'removed/cmake.exe')
                                if line.startswith('cmake_executable=') else line for line in config_file.read_text().splitlines()))
                            absent = run(*cmd, check=False)
                            self.assertNotEqual(absent.returncode, 0)
                            self.assertIn('Prepared OpenCV tool', absent.stderr)
                        finally:
                            config_file.write_bytes(original_config)
                        original_chains = chains.read_bytes()
                        data = json.loads(original_chains)
                        rc = next((Path(t['compiler']['path']) for t in data['toolchains'] if t['language'] == 'RC'), None)
                        other = 'arm64' if g['architecture'] == 'x64' else 'x64'
                        if rc and (opposite := rc.parent.parent / other / 'rc.exe').is_file():
                            try:
                                for t in data['toolchains']:
                                    if t['language'] in ('C', 'CXX'):
                                        t['compiler']['path'] = str(opposite)
                                chains.write_text(json.dumps(data))
                                foreign = run(*cmd, check=False)
                                self.assertNotEqual(foreign.returncode, 0)
                                self.assertIn('Non-native clang-cl', foreign.stderr)
                            finally:
                                chains.write_bytes(original_chains)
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
