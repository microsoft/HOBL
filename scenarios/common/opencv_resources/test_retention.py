# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from .results import measure, report_series
from .retention import cleanup_after_pass, register_tree
from .test_results import configuration


HERE = Path(__file__).resolve().parent
GROUP, DIAG, OWNER = 'a' * 16, 'b' * 16, 'c' * 32


class RetentionTests(unittest.TestCase):
    def test_partial_score_does_not_authorize_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = configuration(True, opencv_version='5.x', loops='2')
            groups = {'5.x': {'group': GROUP, 'opencv_commit': 'a' * 40}}
            def invoke(ref, group, phase, loop):
                return ('HOBL_OPENCV_LOOP={"status":"passed","seconds":1}' if loop == 1 else
                        'HOBL_OPENCV_LOOP={"status":"failed","reason":"build failed"}')
            with self.assertLogs(level='ERROR'):
                self.assertFalse(measure(tmp, 'opencv_build', 'run_000', 'dut', 'host', config, groups, invoke))
            self.assertTrue((Path(tmp) / 'opencv_build_results.csv').is_file())

    def test_keep_switch_is_not_a_measurement_parameter(self):
        for win in (True, False):
            default = configuration(win)
            self.assertEqual(default, configuration(win, keep_build_dirs='false'))
            keep = configuration(win, keep_build_dirs='true')
            self.assertTrue(keep['keep_build_dirs'])
            self.assertEqual(report_series('dut', default, {}), report_series('dut', keep, {}))
            with self.assertRaisesRegex(ValueError, 'keep_build_dirs'):
                configuration(win, keep_build_dirs='maybe')

    def test_only_a_complete_passing_archive_can_clean_either_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            s = SimpleNamespace(config=dict(warmup_loops=1, loops=2, part_loops=1, workspace_volume='E-ReFS'),
                                groups={'5.x': {'group': GROUP}}, build_owners={}, platform='windows',
                                result_dir=run, collection_enabled='1', all_loops_passed=True,
                                target='remote resources', _call=Mock())
            for group, checks in ((GROUP, ('warmup_1', 'measured_1', 'measured_2')), (DIAG, ('parts_1',))):
                output = f'HOBL_OPENCV_GROUP={group}\r\nHOBL_OPENCV_OWNER={OWNER}\r\n'
                self.assertEqual(output, register_tree(s, output))
                with self.assertRaises(ValueError):
                    register_tree(s, output)
                raw = run / 'opencv_raw' / group
                raw.mkdir(parents=True)
                (raw / 'build-owner.txt').write_text(OWNER)
                for check in checks:
                    (raw / (check + '_check.log')).touch()
            with self.assertRaisesRegex(ValueError, 'passing archive'):
                cleanup_after_pass(s)
            (run / '.PASS').touch()
            s.config['keep_build_dirs'] = True
            cleanup_after_pass(s)
            del s.config['keep_build_dirs']
            s.all_loops_passed = False
            cleanup_after_pass(s)
            s.all_loops_passed, s.collection_enabled = True, '0'
            cleanup_after_pass(s)
            s.collection_enabled = '1'
            marker = run / 'opencv_raw' / DIAG / 'build-owner.txt'
            marker.write_text('stale')
            with self.assertRaisesRegex(ValueError, 'does not belong'):
                cleanup_after_pass(s)
            marker.write_text(OWNER)
            witness = marker.with_name('parts_1_check.log')
            witness.unlink()
            with self.assertRaisesRegex(ValueError, 'Missing archived'):
                cleanup_after_pass(s)
            s._call.assert_not_called()
            witness.touch()
            for platform, arg in (('windows', 'E-ReFS'), ('macos', 'remove-build.sh')):
                s.platform = platform
                cleanup_after_pass(s)
                for call, group in zip(s._call.call_args_list, (GROUP, DIAG)):
                    cmd = call.args[0][1]
                    self.assertTrue(all(x in cmd for x in (arg, group, OWNER)))
                self.assertEqual(s._call.call_count, 2)
                s._call.reset_mock()

    @unittest.skipUnless(shutil.which('cmake'), 'CMake required')
    def test_reservation_never_reuses_an_existing_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / 'reserve.cmake'
            script.write_text('cmake_minimum_required(VERSION 3.24)\ninclude("${HELPER}")\n'
                              'hobl_reserve_build("${GROUP}")\nmessage("reserved=${key}:${build_owner}")\n')
            def reserve():
                result = subprocess.run(['cmake', f'-DHELPER={HERE / "reserve-build.cmake"}', f'-DWORK_ROOT={root}',
                                         f'-DGROUP={GROUP}', '-P', str(script)], text=True, capture_output=True, check=True)
                return result.stderr.strip().split('reserved=')[1].split(':')
            group, owner = reserve()
            self.assertEqual(group, GROUP)
            other, _ = reserve()
            self.assertNotEqual(other, group)
            tree = root / ('b-' + group)
            self.assertEqual((tree / '.hobl-opencv-owner').read_text(), owner)
            shutil.rmtree(tree)
            again, new_owner = reserve()
            self.assertEqual(again, GROUP)
            self.assertNotEqual(owner, new_owner)

    def test_native_remove_is_confined_to_owned_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp) / 'bin'
            scripts = bin_dir / 'resources'
            scripts.mkdir(parents=True)
            work = bin_dir / 'opencv_build_work'
            build = work / ('b-' + GROUP)
            build.mkdir(parents=True)
            marker = build / '.hobl-opencv-owner'
            marker.write_text(OWNER)
            if os.name == 'nt':
                readonly = build / 'readonly.obj'
                readonly.touch()
                readonly.chmod(0o444)
            outside = Path(tmp) / 'evidence'
            outside.mkdir()
            witness = outside / 'untouched'
            witness.touch()
            def link(path, dest):
                if os.name == 'nt':
                    subprocess.run(['cmd', '/d', '/c', 'mklink', '/J', str(path), str(dest)],
                                   check=True, capture_output=True)
                else:
                    path.symlink_to(dest, target_is_directory=True)
            link(build / 'nested', outside)
            link(work / ('b-' + DIAG), outside)
            (outside / '.hobl-opencv-owner').write_text(OWNER)
            if os.name == 'nt':
                source = HERE.parents[1] / 'windows/opencv_build/opencv_build_resources'
                for name in ('Remove-OpenCvBuild.ps1', 'Get-OpenCvWorkspace.ps1'):
                    shutil.copy(source / name, scripts)
                def command(group, owner):
                    return ['pwsh', '-NoProfile', '-File', str(scripts / 'Remove-OpenCvBuild.ps1'),
                            '-WorkspaceVolume', 'default', '-Group', group, '-Owner', owner]
            else:
                shutil.copy(HERE.parents[1] / 'macos/mac_opencv_build/mac_opencv_build_resources/remove-build.sh', scripts)
                def command(group, owner):
                    return ['/bin/sh', str(scripts / 'remove-build.sh'), group, owner]
            for group, owner in ((GROUP, '0' * 32), (DIAG, OWNER), ('../evidence', OWNER)):
                self.assertNotEqual(subprocess.run(command(group, owner), capture_output=True).returncode, 0)
                self.assertTrue(marker.exists())
            removed = subprocess.run(command(GROUP, OWNER), capture_output=True, text=True, errors='replace')
            self.assertEqual(removed.returncode, 0, removed.stderr)
            self.assertFalse(build.exists())
            self.assertTrue(witness.exists())
