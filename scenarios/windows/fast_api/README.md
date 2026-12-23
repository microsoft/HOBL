# FastAPI Build & Test Workload

Python developer inner-loop benchmark. It builds the [FastAPI](https://github.com/fastapi/fastapi)
library from source using a PEP 517 build (PDM backend), then runs the project's full test
suite under `coverage`. It measures **build time** and **test time** separately and reports
their sum as the scenario runtime — a proxy for Python package build + test performance.

## What HOBL sets up (from `fast_api_resources/fast_api_prep.ps1`)

- Python 3.12.10 via pyenv (isolated venv)
- Visual Studio 2022 C++ build tools (for native extension builds)
- Git (winget)
- Clones `https://github.com/fastapi/fastapi.git` to `<drive>\fastapi` by default (see [Workload drive](#workload-drive-hobl-on-windows) below)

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

## Workload drive (HOBL on Windows)

When running under HOBL on Windows, set `workload_drive` under `[fast_api]` (or pass `fast_api:workload_drive=...`) to select where FastAPI's workload files live:

- **Omitted / empty (default)**: Keeps today's default layout (`<scriptDrive>\fastapi` and `<scriptDrive>\hobl_bin\fast_api_resources\.venv`) and prep marker (`fast_api11`) with no re-prep on existing DUTs.
- **Drive letter** (`E:`, also accepting `E` or `E:\`): Targets that mounted, fixed local volume directly.
- **`devdrive`**: Read-only discovery via `fsutil.exe devdrv query` (requires an elevated session on an English Windows OS); requires exactly one fixed, lettered, trusted Windows Dev Drive and fails fast otherwise.

When `workload_drive` is set:

- **What moves to `<drive>\hobl_workloads\fast_api\`**: FastAPI checkout (`fastapi`), isolated `.venv` (packages and `uv.exe`), `uv` cache (via `--cache-dir`), and process-scoped workload `TEMP` / `TMP` / `TMPDIR`.
- **What stays on the OS drive**: `pyenv` and the base CPython interpreter (following Microsoft's Dev Drive guidance to keep tools/runtimes on the OS drive), Visual Studio / Git, the `pip` cache used during prep, and HOBL logs, CSV results, and `prep_status` markers.
- **Validation & prep marker**: Uses the shared `utilities/open_source/workload_drive.{py,ps1}` helpers. Requires a fixed local filesystem with at least `2 GB` free for prep (`512 MB` for run) and passes a write probe before installs begin. When prep status checks are enabled (default), prep is tracked by `fast_api11_drive_<letter>` plus `<drive>\hobl_workloads\fast_api\.prep_complete` (verifying matching volume/root and required checkout/venv files), so reformatting the volume or removing the checkout or `.venv` triggers a re-prep.
- **NTFS vs. Dev Drive control**: Use an explicit OS drive letter (e.g., `fast_api:workload_drive=C:`) as the NTFS control against `fast_api:workload_drive=devdrive` (or `E:`) rather than comparing unset vs. `devdrive`, so both conditions share the exact same layout, `TEMP`, and `uv` cache policy.

**Result attribution**: Every run (including when `workload_drive` is unset) logs the drive facts and full `fsutil devdrv query` output before timing starts, and writes `workload_mode` (`default`, `explicit`, or `devdrive`), `workload_drive`, `workload_filesystem`, and `workload_devdrive` (`trusted`, `untrusted`, `no`, or `unknown`) to `fast_api_results.csv`.

## Notes

- The PEP 517 build spins up its own isolated environment. On a proxied corporate network,
  set `$env:UV_DEFAULT_INDEX` (uv) and `$env:PIP_INDEX_URL` (pip) to your approved PyPI mirror.
- HOBL default: 5 loops (each loop = build + test). Works on x64 and ARM64.
- Set `fast_api:workers=auto` or a non-negative integer to select pytest workers;
  the default `0` keeps tests serial. On macOS, use `mac_fast_api:workers`.
  Example: `hobl.cmd -s fast_api fast_api:loops=1 fast_api:workers=auto`.
- For serial runs, use `pytest -n 0 --dist no` with the same coverage options and test paths.
