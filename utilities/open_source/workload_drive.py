# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

import logging
import os
import re
import subprocess
from core.parameters import Params


HELPER_PS1 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "workload_drive.ps1")

_DRIVE_RE = re.compile(r"([A-Za-z])(?::[\\/]?)?")
_SCENARIO_RE = re.compile(r"[A-Za-z0-9_-]+")


def _remote_helper_path(scenario):
    return f"{scenario.target}\\workload_drive.ps1"


def _join_relative_paths(name, paths):
    if isinstance(paths, str):
        paths = (paths,)
    cleaned = []
    for raw in paths:
        if not raw:
            continue
        item = raw.strip().rstrip("\\/")
        if not item:
            continue
        if any(ch in item for ch in (";", '"', "\r", "\n")):
            raise ValueError(f"{name} entry '{item}' contains unsupported characters.")
        cleaned.append(item)
    return ";".join(cleaned)


def resolve_workload_drive(scenario):
    """Resolve `<scenario>:workload_drive` into `(drive, require_devdrive)`."""
    raw = Params.get(scenario.module, "workload_drive").strip()
    if not raw:
        return "", False

    if raw.lower() == "devdrive":
        helper = _remote_helper_path(scenario)
        args = subprocess.list2cmdline(
            ["-NoProfile", "-NonInteractive", "-File", helper, "-Action", "Discover"]
        )
        output = scenario._call(["pwsh", args]).strip()
        lines = [line.strip() for line in output.splitlines() if line.strip()]
        found = [
            line.removeprefix("DEVDRIVE:").strip()
            for line in lines
            if line.startswith("DEVDRIVE:")
        ]
        if len(found) != 1 or not re.fullmatch(r"[A-Z]:", found[0]):
            details = "; ".join(lines) if lines else "no lettered volumes found"
            raise RuntimeError(
                f"{scenario.module}:workload_drive=devdrive requires one trusted Dev Drive on the DUT; "
                f"found {', '.join(found) or 'none'} ({details})."
            )
        logging.info("%s selected Windows Dev Drive %s", scenario.module, found[0])
        return found[0], True

    match = _DRIVE_RE.fullmatch(raw)
    if match:
        return match.group(1).upper() + ":", False

    raise ValueError(
        f"{scenario.module}:workload_drive must be 'devdrive' or a drive letter such as 'E:'."
    )


def check_workload_prepared(scenario, drive, required_files=(), required_dirs=(), version=""):
    """Verify the target workload drive receipt and required relative files/dirs on the DUT."""
    match = _DRIVE_RE.fullmatch(drive.strip())
    if not match:
        raise ValueError(f"Expected a drive letter such as 'E:', got '{drive}'.")
    target_drive = match.group(1).upper() + ":"

    if not _SCENARIO_RE.fullmatch(scenario.module):
        raise ValueError(f"Unsupported scenario name '{scenario.module}'.")

    joined_files = _join_relative_paths("required_files", required_files)
    joined_dirs = _join_relative_paths("required_dirs", required_dirs)
    if any(ch in version for ch in ('"', "\r", "\n")):
        raise ValueError("version contains unsupported characters.")

    helper = _remote_helper_path(scenario)
    argv = [
        "-NoProfile",
        "-NonInteractive",
        "-File",
        helper,
        "-Action",
        "CheckPrepared",
        "-WorkloadDrive",
        target_drive,
        "-Scenario",
        scenario.module,
    ]
    if joined_files:
        argv.extend(["-RequiredFiles", joined_files])
    if joined_dirs:
        argv.extend(["-RequiredDirs", joined_dirs])
    if version:
        argv.extend(["-Version", version])

    output = scenario._call(["pwsh", subprocess.list2cmdline(argv)]).strip()
    if any(line.strip() == "PREPARED: READY" for line in output.splitlines()):
        return True

    logging.info(
        "%s workload drive %s requires re-prep (%s).",
        scenario.module,
        target_drive,
        output or "unknown state",
    )
    return False
