# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

"""Run from the repo root: python -m unittest scenarios.common.opencv_resources.test_versions"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

from .versions import measurements, prepared_commit, selected_versions


class VersionTests(unittest.TestCase):
    def test_selection_and_result_names(self):
        self.assertEqual(selected_versions('both'), ('4.x', '5.x'))
        self.assertEqual(selected_versions('4.10'), ('4.10.0',))
        with self.assertRaises(ValueError):
            selected_versions('../4.x')
        revisions = {'4.x': 'a' * 40, '5.x': 'b' * 40}
        self.assertEqual([x[-1] for x in measurements(revisions, 2)],
                         ['_4.x_loop1', '_5.x_loop1', '_4.x_loop2', '_5.x_loop2'])
        self.assertEqual(list(measurements({'4.10.0': 'a' * 40}, 1))[0][-1], '')

    def test_fetch_configure_and_replay(self):
        # A real local Git remote and tiny CMake build; no installs, GitHub or lab equipment.
        with tempfile.TemporaryDirectory(prefix='hobl opencv ') as tmp:
            root = Path(tmp)
            origin = root / 'upstream'
            origin.mkdir()
            resources = root / 'hobl_bin' / 'opencv_build_resources'
            resources.mkdir(parents=True)
            script = resources / 'prepare.cmake'
            shutil.copyfile(Path(__file__).with_name(script.name), script)
            url = 'https://github.com/opencv/opencv.git'
            env = dict(os.environ, GIT_CONFIG_GLOBAL=str(root / 'gitconfig'), GIT_CONFIG_NOSYSTEM='1',
                       GIT_ALLOW_PROTOCOL='file')

            def run(*cmd, check=True, **extra_env):
                return subprocess.run(cmd, cwd=origin, env={**env, **extra_env}, capture_output=True,
                                      text=True, errors='replace', check=check)

            def prep(version, success=True):
                p = run('cmake', f'-DVERSION_LABEL={version}', '-P', script, check=False)
                self.assertEqual(p.returncode == 0, success, p.stdout + p.stderr)
                if success:
                    return prepared_commit(p.stdout)
                self.assertNotIn('HOBL_OPENCV_COMMIT=', p.stdout)

            run('git', 'config', '--global', f'url.{origin.as_uri()}.insteadOf', url)
            run('git', 'init', '-b', '4.x')
            run('git', 'config', 'user.name', 'Fixture')
            run('git', 'config', 'user.email', 'fixture@example.invalid')
            (origin / 'CMakeLists.txt').write_text(
                'cmake_minimum_required(VERSION 3.24)\nproject(fixture C)\n'
                'set(CMAKE_INSTALL_PREFIX "${CMAKE_BINARY_DIR}/install" CACHE PATH "" FORCE)\n'
                'add_executable(opencv_version version.c)\ninstall(TARGETS opencv_version DESTINATION bin)\n')
            (origin / 'version.c').write_text('int main(void) { return 0; }\n')
            run('git', 'add', '.')
            run('git', 'commit', '-m', 'release')
            original = run('git', 'rev-parse', 'HEAD').stdout.strip()
            run('git', 'tag', '-a', '4.10.0', '-m', 'annotated')
            run('git', 'branch', '5.x')

            self.assertEqual([prep(v) for v in selected_versions('both')], [original, original])
            run('git', 'commit', '--allow-empty', '-m', 'new tip')
            updated = run('git', 'rev-parse', 'HEAD').stdout.strip()
            work = resources.parent / 'opencv_build_work'
            previous = work / '4.x' / 'build' / 'old-output'
            previous.touch()
            self.assertEqual(prep('4.x'), updated)
            self.assertFalse(previous.exists())
            self.assertEqual((work / '5.x' / 'build' / '.hobl-opencv-commit').read_text(), original)
            self.assertEqual(prep(selected_versions('4.10')[0]), original)
            self.assertEqual(prep(original), original)
            prep('99.99.0', success=False)

            if os.name == 'nt':
                data = root / 'hobl_data'
                data.mkdir()
                run_script = 'opencv_build_run.ps1'
                real = Path(__file__).resolve().parents[2] / 'windows' / 'opencv_build' / resources.name
                shutil.copyfile(real / run_script, resources / run_script)
                # The DUT refreshes PATH from the registry; the fixture may use VS's bundled CMake.
                runner = ('function cmake { & $env:FIXTURE_CMAKE @args }; '
                          '& $env:FIXTURE_RUN -OpenCVVersion $env:REF -Commit $env:SHA -Loop 1 -Suffix $env:SUFFIX; '
                          'exit $LASTEXITCODE')
                for version, sha, _, suffix in measurements({'4.x': updated, '5.x': original}, 1):
                    p = run('pwsh', '-NoProfile', '-Command', runner, check=False, FIXTURE_RUN=str(resources / run_script),
                            FIXTURE_CMAKE=shutil.which('cmake'), REF=version, SHA=sha, SUFFIX=suffix)
                    self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                    result = (data / f'opencv_build{suffix}_results.csv').read_text(encoding='utf-8-sig')
                    self.assertIn(f'opencv_commit,{sha}\n', result)
                    self.assertIn(f'opencv_ref,{version}\n', result)
                    self.assertRegex(result, r'scenario_runtime,[0-9]')
                self.assertEqual(len(list(data.glob('*_results.csv'))), 2)

            (work / '4.x' / 'src' / 'version.c').write_text('modified\n')
            prep('4.x', success=False)
            self.assertEqual((work / '4.x' / 'src' / 'version.c').read_text(), 'modified\n')
