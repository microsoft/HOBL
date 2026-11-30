# OpenCV Build Workload

Builds [OpenCV](https://github.com/opencv/opencv) from source. Windows builds the Release
"world" library with MSVC/MSBuild; macOS builds Release with Make and examples enabled.
`scenario_runtime` is wall-clock **build time**, not OpenCV application runtime.

## Choose the source (Windows and macOS)

| HOBL parameter `opencv_version` | Builds per loop |
|---|---|
| `both` (default) | Current `4.x`, then current `5.x`, measured separately |
| `4.x` or `5.x` | Only that branch |
| `4.10` or `4.10.0` | Only the exact `4.10.0` tag (the historical HOBL source) |
| Full lowercase, 40-character commit SHA | Only that revision; use this to replay a reported branch tip |

For example, append `opencv_build:opencv_version=4.10` to a Windows HOBL command,
or `mac_opencv_build:opencv_version=4.10` to a macOS one. A two-part release means
`major.minor.0`, **not** the latest patch. An absent tag (including a future release)
or an unreachable commit fails setup; HOBL does not substitute a branch or cached revision.

Each setup fetches the requested sources on the DUT, configures separate build trees under
`hobl_bin/opencv_build_work/<version>`, and records each resolved commit **before** measurement.
GitHub access is required even with cached tools. Inner loops reuse that selection; a new
setup can see a newer tip. A tip change replaces only that version's managed build tree.
Legacy `opencv` checkouts and other versions are not removed.

Each successful build has a `*_results.csv` with the original build metrics plus `opencv_ref`,
`opencv_commit` and `loop`. Multiple builds use separate files (e.g.
`opencv_build_4.x_loop1_results.csv` and `opencv_build_5.x_loop1_results.csv`).
A single version and one loop keep the original `<scenario>_results.csv` filename.
Use one pinned revision per job for dashboards that require that name, for power measurements
of one build, or for cross-machine comparisons. The two-branch job is **not** one score
comparable to historical `4.10.0`. Fetch, configure, clean and verification are outside the build timer.

Windows tool prep installs Visual Studio 2022, Git and CMake 4.1.1. macOS retains the existing
Xcode, Homebrew and `ffmpeg@6` setup. Allow disk space and time for two builds by default.

## Run it standalone (Windows)

```powershell
winget install --id git.git --source winget
winget install --id KitWare.CMake --source winget
# + Visual Studio 2022 with "Desktop development with C++"

git clone https://github.com/opencv/opencv.git
cd opencv
git checkout tags/4.10.0
mkdir build_msvc; cd build_msvc

cmake -S .. -B . -G "Visual Studio 17 2022" -DBUILD_opencv_world=ON `
  -DBUILD_TESTS=OFF -DBUILD_PERF_TESTS=OFF -DWITH_PYTHON=OFF

# Timed workload
cmake --build . --config Release
# Untimed installation
cmake --build . --target INSTALL --config Release
```

## Notes

- The CMake flags above are representative — see
  [the shared source and configure step](../../common/opencv_resources/prepare.cmake) for the exact configuration HOBL uses.
- Default: 1 loop. Works on x64 and ARM64.
