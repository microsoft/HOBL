# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

"""Stage or verify the private Windows CPython used by an explicit workload drive."""
import argparse
import encodings
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import time
import _winapi


def _retry_on_lock(action):
    # Newly written or executed Windows binaries can briefly be locked by AV scans or process teardown.
    for delay in (0.1, 0.2, 0.4, 0.8, 1.0, 1.5, None):
        try:
            return action()
        except PermissionError as error:
            if delay is None or getattr(error, "winerror", None) not in (5, 32):
                raise
            time.sleep(delay)


def verify(runtime, venv=None):
    volume = Path(runtime.anchor).stat().st_dev
    base = runtime.resolve(strict=True)
    prefix = venv.resolve(strict=True) if venv else base
    locations = {
        "executable": (sys.executable, prefix),
        "base executable": (sys._base_executable, base),
        "Python DLL": (_winapi.GetModuleFileName(sys.dllhandle), base),
        "standard library": (sysconfig.get_path("stdlib"), base),
        "imported encodings": (encodings.__file__, base),
    }
    if Path(sys.prefix).resolve(strict=True) != prefix or Path(sys.base_prefix).resolve(strict=True) != base:
        raise ValueError(f"expected prefix {prefix} and base {base}, got {sys.prefix} and {sys.base_prefix}")
    print(f"FastAPI base prefix: {base}")
    for label, (location, expected) in locations.items():
        path = Path(location).resolve(strict=True)
        if not path.is_relative_to(expected) or path.stat().st_dev != volume:
            raise ValueError(f"{label} at {path} is not under {expected} on the selected volume")
        print(f"FastAPI {label}: {path}")


def stage(runtime, version):
    source = Path(sys.base_prefix).resolve(strict=True)
    target = runtime.resolve()
    if target.is_relative_to(source) or source.is_relative_to(target):
        raise ValueError(f"private runtime {target} overlaps the shared Python at {source}")
    volume = Path(runtime.anchor).stat().st_dev
    if runtime.parent.stat().st_dev != volume or (runtime.exists() and runtime.stat().st_dev != volume):
        raise ValueError(f"runtime path {runtime} is not on the selected volume")

    def exclude(directory, names):
        folder = Path(directory)
        # Copy installed CPython components, not another scenario's packages or launchers.
        if folder == source:
            components = {"lib", "dlls", "include", "libs", "tcl", "tools", "doc", "license.txt", "news.txt"}
            return [n for n in names if n.lower() not in components and not n.lower().endswith(".dll")
                    and not (n.lower().startswith("python") and n.lower().endswith((".exe", ".zip")))]
        return [n for n in names if n == "__pycache__" or (folder == source / "Lib" and n.lower() == "site-packages")]

    def check_base(directory):
        subprocess.run([directory / "python.exe", "-I", "-B", __file__, "verify", directory, version],
                       check=True, stdout=subprocess.DEVNULL)

    if runtime.exists() or runtime.is_symlink():
        if (not runtime.is_dir() or runtime.is_symlink() or runtime.is_junction()
                or not (runtime / ".hobl-runtime").is_file()):
            raise ValueError(f"refusing to reuse or overwrite an unmanaged runtime at {runtime}")
        try:
            check_base(runtime)
            return
        except (OSError, subprocess.CalledProcessError) as error:
            print(f"Rebuilding damaged private CPython at {runtime}: {error}", flush=True)
            _retry_on_lock(lambda: shutil.rmtree(runtime) if runtime.exists() else None)

    # A failed copy must not leave a partial installation for a later prep to reuse.
    print(f"Staging private CPython from {source} to {runtime}", flush=True)
    with tempfile.TemporaryDirectory(prefix=".python-stage-", dir=runtime.parent) as temp:
        staged = Path(temp) / "runtime"
        shutil.copytree(source, staged, ignore=exclude)
        check_base(staged)
        (staged / ".hobl-runtime").touch()
        _retry_on_lock(lambda: staged.rename(runtime))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("stage", "verify"))
    parser.add_argument("runtime", type=Path)
    parser.add_argument("version", help="pinned pyenv-win version, including -arm on ARM64")
    parser.add_argument("--venv", type=Path)
    args = parser.parse_args()
    try:
        platform = "win-arm64" if args.version.endswith("-arm") else "win-amd64"
        if sys.version.split()[0] != args.version.removesuffix("-arm") or sysconfig.get_platform() != platform:
            raise ValueError(f"expected {args.version} ({platform}), got {sys.version.split()[0]} ({sysconfig.get_platform()})")
        if args.action == "stage":
            stage(args.runtime, args.version)
        else:
            verify(args.runtime, args.venv)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f" ERROR - FastAPI Python runtime: {error}")
