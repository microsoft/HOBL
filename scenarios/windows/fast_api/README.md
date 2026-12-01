# FastAPI Build & Test Workload

Python developer inner-loop benchmark. It builds the [FastAPI](https://github.com/fastapi/fastapi)
library from source using a PEP 517 build (PDM backend), then runs the project's full test
suite under `coverage`. It measures **build time** and **test time** separately and reports
their sum as the scenario runtime — a proxy for Python package build + test performance.

## What HOBL sets up (from `fast_api_resources/fast_api_prep.ps1`)

- Python 3.12.10 via pyenv (isolated venv)
- Visual Studio 2022 C++ build tools (for native extension builds)
- Git (winget)
- Clones `https://github.com/fastapi/fastapi.git` to `<drive>\fastapi`

## Choose a workload drive (Windows HOBL)

To use a mounted, writable local drive on the **DUT**, set this in the study profile:

```ini
[fast_api]
workload_drive = E:
```

FastAPI uses `E:\hobl_workloads\fast_api\` for its checkout (`fastapi`), private venv (`.venv`), uv cache (`uv-cache`) and temporary files (`tmp`). Use a workspace writable only by trusted accounts. Logs identify the volume, filesystem and paths. A junction or mount point that redirects a workload directory to another volume is rejected.

Only FastAPI operations and their children use the workload temp/cache. Git, Visual Studio and pyenv installation use the original temp. The venv still uses the shared pyenv Python and its standard library; selecting `E:` does not move all disk I/O there. Framework resources, plugins, logs and results stay in their usual locations.

Leave the setting empty or omit it to keep the original paths and prep marker (`fast_api11`). With prep checks enabled and an explicit drive, HOBL requires both a DUT marker keyed by drive letter and volume GUID, and a matching receipt in the private venv. Replacing the disk at `E:` or losing the receipt triggers prep. Existing drive-letter-only setups re-prep once; the unconfigured default does not.

## Run it standalone (Windows)

```powershell
# 1. Prerequisites
winget install --id Git.Git --source winget
pyenv install 3.12.10; pyenv local 3.12.10

# 2. Clone the repo
git clone https://github.com/fastapi/fastapi.git
cd fastapi

# 3. Isolated venv + build/test tooling
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install uv==0.12.23
python -m uv sync --no-dev --group tests --extra all --inexact --python .\.venv\Scripts\python.exe

# 4. Timed workload
uv build --python .\.venv\Scripts\python.exe    # PEP 517 build -> dist/
$env:PYTHONPATH = ".\docs_src"
python -m pytest -n auto --dist loadgroup --cov --cov-context=test tests scripts\tests
```

## Notes

- The PEP 517 build spins up its own isolated environment. On a proxied corporate network,
  set `$env:UV_DEFAULT_INDEX` (uv) and `$env:PIP_INDEX_URL` (pip) to your approved PyPI mirror.
- HOBL default: 5 loops (each loop = build + test). Works on x64 and ARM64.
- On both Windows and macOS, `workers` defaults to `auto`: pytest-xdist chooses the worker count.
  To override it, set `fast_api:workers` (Windows) or `mac_fast_api:workers` (macOS)
  to a positive integer for a fixed count or `0` to run serially.
- For serial runs, use `pytest -n 0 --dist no` with the same coverage options and test paths.
