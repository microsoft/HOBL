# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

"""PetClinic host and verifier tests; no DUT, network or Maven installation needed."""

import hashlib
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[4]
COMMON = ROOT / "utilities" / "open_source" / "petclinic"


def load_scenario(platform):
    name = "spring_petclinic" if platform == "windows" else "mac_spring_petclinic"
    path = ROOT / "scenarios" / platform / name / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    app = SimpleNamespace(Scenario=type("Scenario", (), {"setUp": lambda self: None}))
    params = Mock()
    params.get.side_effect = lambda section, key: {"platform": platform, "loops": "2"}[key]
    with patch.dict(sys.modules, {
        "core": SimpleNamespace(app_scenario=app),
        "core.app_scenario": app,
        "core.parameters": SimpleNamespace(Params=params),
    }):
        spec.loader.exec_module(module)
    scenario = module.SpringPetClinic() if platform == "windows" else module.MacSpringPetClinic()
    scenario.dut_exec_path = "hobl_bin"
    scenario.result_dir = "results"
    scenario.prep_status_enable = True
    for method in ("_call", "_upload", "_copy_data_from_remote", "checkPrepStatus",
                   "_check_remote_file_exists", "createPrepStatusControlFile"):
        setattr(scenario, method, Mock())
    return scenario


class HostTests(unittest.TestCase):
    def test_prep_uploads_shared_files_and_cached_loops_preserve_them(self):
        for platform, sep in (("windows", "\\"), ("macos", "/")):
            with self.subTest(platform=platform):
                scenario = load_scenario(platform)
                scenario.checkPrepStatus.side_effect = ["missing", "", ""]
                scenario._check_remote_file_exists.side_effect = [True, False]
                scenario.setUp()
                uploads = [
                    call(f"scenarios\\{platform}\\{scenario.module}\\{scenario.resources}", "hobl_bin"),
                    call(r"utilities\open_source\petclinic", scenario.target),
                ]
                self.assertEqual(scenario._upload.call_args_list, uploads)
                scenario.createPrepStatusControlFile.assert_called_once_with(scenario.prep_version)
                scenario.setUp()
                scenario.runTest()
                scenario._check_remote_file_exists.assert_called_with(
                    sep.join((scenario.resources, "petclinic", "VerifyPetClinic.class")))
                self.assertEqual(scenario._upload.call_args_list, uploads)
                self.assertEqual(scenario._call.call_count, 3)  # One prep, two loops.
                scenario.setUp()  # A stale prep marker must not reuse missing resources.
                self.assertEqual(scenario._upload.call_args_list, uploads * 2)

    def test_failed_prep_does_not_mark_the_scenario_ready(self):
        for platform in ("windows", "macos"):
            with self.subTest(platform=platform):
                scenario = load_scenario(platform)
                scenario._call.side_effect = RuntimeError("verification failed")
                with self.assertRaisesRegex(RuntimeError, "verification failed"):
                    scenario.setUp()
                scenario.createPrepStatusControlFile.assert_not_called()
                scenario._copy_data_from_remote.assert_called_once_with(scenario.result_dir)


class VerifierTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.environ.get("JAVA_HOME"):
            raise unittest.SkipTest("Set JAVA_HOME to the pinned Microsoft JDK to exercise the verifier")
        java_bin = Path(os.environ["JAVA_HOME"]) / "bin"
        cls.java = java_bin / "java"
        info = subprocess.run([cls.java, "-XshowSettings:properties", "-version"],
                              capture_output=True, text=True, check=True).stderr
        cls.props = dict(line.strip().split(" = ", 1) for line in info.splitlines() if " = " in line.strip())
        manifest = (COMMON / "baseline.properties").read_text(encoding="utf-8")
        pins = dict(line.split("=", 1) for line in manifest.splitlines() if not line.startswith("#") and "=" in line)
        if cls.props["java.vendor"] != "Microsoft" or cls.props["java.runtime.version"] != pins["jdk_runtime"]:
            raise unittest.SkipTest("Verifier requires the pinned Microsoft JDK")

        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        subprocess.run([java_bin / "javac", "-d", cls.root, COMMON / "VerifyPetClinic.java"], check=True)
        cls.inventory = b"PASS\tPets\tfind\nSKIP\tPets\tsave\n"
        digest = hashlib.sha256(cls.inventory).hexdigest()
        (cls.root / "baseline.properties").write_text(manifest.replace(pins["tests_sha256"], digest), encoding="utf-8")
        (cls.root / "maven.log").write_text(
            f"Apache Maven {pins['maven']} (fixture)\nJava version: 25, vendor: Microsoft, runtime: {cls.props['java.home']}\n",
            encoding="utf-8")
        cls.reports = cls.root / "target" / "surefire-reports"
        cls.reports.mkdir(parents=True)
        (cls.root / "target" / "jacoco.exec").write_bytes(b"fixture")

    def verify(self, passed="find", skipped="save", **overrides):
        suite = ET.Element("testsuite")
        properties = ET.SubElement(suite, "properties")
        for key in ("java.home", "java.vendor", "java.runtime.version", "os.arch"):
            ET.SubElement(properties, "property", name=key, value=overrides.get(key, self.props[key]))
        ET.SubElement(ET.SubElement(suite, "testcase", classname="Pets", name=skipped), "skipped")
        ET.SubElement(suite, "testcase", classname="Pets", name=passed)
        ET.ElementTree(suite).write(self.reports / "TEST-Pets.xml", encoding="utf-8")
        return subprocess.run([self.java, "-cp", ".", "VerifyPetClinic", "maven.log", "cases.tsv"],
                              cwd=self.root, capture_output=True, text=True)

    def test_order_does_not_change_the_inventory(self):
        result = self.verify()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / "cases.tsv").read_bytes(), self.inventory)

    def test_same_totals_with_a_renamed_or_differently_skipped_test_are_rejected(self):
        for passed, skipped in (("renamed", "save"), ("save", "find")):
            with self.subTest(passed=passed, skipped=skipped):
                result = self.verify(passed, skipped)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Test inventory differs", result.stderr)

    def test_different_surefire_runtime_is_rejected(self):
        result = self.verify(**{"java.runtime.version": "another build"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Wrong Surefire java.runtime.version", result.stderr)
