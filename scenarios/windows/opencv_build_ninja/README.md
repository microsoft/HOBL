# OpenCV 4.10.0 Windows Ninja/LLVM baseline

Select `opencv_build_ninja` on a Windows DUT for a separate, opt-in measurement.
The existing Windows and macOS scenarios keep their main-branch behavior.

| Device and tool stack | Workspace | HOBL checkout | Scenario | Example short report name |
|---|---|---|---|---|
| Windows N1X, MSBuild + MSVC | NTFS | Unmodified [main `b31b5a5`](https://github.com/microsoft/HOBL/commit/b31b5a512a0587f7df4b52d7685f65363ec7be3a) | `opencv_build` | `cv_ms_ntfs` |
| Same N1X, MSBuild + MSVC | ReFS | Same unmodified main | `opencv_build` | `cv_ms_refs` |
| Same N1X, Ninja + LLVM | NTFS | This PR | `opencv_build_ninja` | `cv_nj_ntfs` |
| Same N1X, Ninja + LLVM | ReFS | Same PR head | `opencv_build_ninja` | `cv_nj_refs` |
| Mac M5 Pro, default Make / system compiler | APFS | Same unmodified main | `mac_opencv_build` | `cv_mac_apfs` |

Use the existing device profiles. For each row set `global:iterations=5`,
leave the scenario's `loops=1`, and assign the distinct `global:module_name`
above. Retain the job ID, the five run archives and the original seconds in
order. Use the arithmetic mean of the five predeclared one-build iterations
only when all five pass. Record failed attempts and reruns separately. Read
`scenario_runtime` from each run (Windows `build_time`, macOS `build_real`).
For Windows versus Mac use `100 * (Windows mean / APFS mean - 1)`. Within each Windows
stack compare ReFS against its own NTFS row. Keep the same OpenCV and HOBL
revisions within each pair, match tool versions and concurrency settings,
and record run order and cache policy. The new Windows job retains the Windows feature flags
and times the clean Release build of [OpenCV 4.10.0](https://github.com/opencv/opencv/tree/71d3237a093b60a27601c20e9ee6c3e52154e8b1).
Clean, installation and running the installed version program are outside the
timer. `opencv_build_ninja_results.csv` contains the main scenario's metric
keys; use `build_time` or `scenario_runtime` in seconds.

### Stage and verify the workspace

This comparison moves the OpenCV source, source-local download cache, build
tree (objects and libraries) and installation together. Keep the toolchain,
SDK, environment (including TEMP/TMP) and HOBL log location fixed within each
Windows pair. Record their paths, cache state, device/power profile, storage
backing (physical disk or VHDX) and Dev Drive/Defender mode if applicable.
Do not move just the result archive. These are **workspace placements**, not
a full toolchain relocation or an isolated filesystem speedup.

The normal Windows HOBL runner stages scripts in `C:\hobl_bin`. Unmodified
`opencv_build` derives `C:\opencv` from its script drive; this PR's scenario
uses `C:\hobl_bin\opencv_build_ninja_work`. Neither selects a filesystem by
report name. On a dedicated, approved lab profile, provision the **work root**
below as a fresh directory backed by the intended volume **before prep**.
One option is a lab-managed directory junction to a private per-stack directory
on the selected local volume. Use an isolated profile snapshot for each
placement, with the corresponding prep marker absent. If the stock ReFS
placement cannot be provisioned without disturbing an existing checkout,
leave that row pending rather than changing the stock scenario.

| Windows scenario | Logical work root | Directory to pass to the volume check |
|---|---|---|
| `opencv_build` (main) | `C:\opencv` | `C:\opencv\build_msvc` |
| `opencv_build_ninja` | `C:\hobl_bin\opencv_build_ninja_work` | `C:\hobl_bin\opencv_build_ninja_work\build` |

Copy [Get-OpenCvWorkspaceVolume.ps1](Get-OpenCvWorkspaceVolume.ps1) to the DUT
as an **external, read-only** check for either checkout. For example, after prep:

```powershell
.\Get-OpenCvWorkspaceVolume.ps1 -BuildDirectory 'C:\opencv\build_msvc' -ExpectedFileSystem ReFS
```

Save the JSON with the run; repeat with `-AfterInstall` to check the installed
version executable. Use `NTFS` for the NTFS row. The check reads the CMake cache
and resolves paths through junctions; missing data, mixed volumes or the wrong
filesystem fail the check. It neither creates volumes nor changes HOBL. On
macOS record the mounted volume and filesystem for the actual source and
build paths (e.g. `df` and `diskutil info`) and confirm APFS before reporting.
Keep internal job/archive links in the authorized lab tracker; publish only
approved references.

### Ninja job prerequisites

Git, PowerShell 7, CMake 4.1.1, Ninja, a VS 2022
native C++ installation with the Windows SDK, and an approved native LLVM
distribution for the DUT. Make CMake and LLVM's `bin` visible on the HOBL
execution account's PATH. Supply `clang.exe`, `clang++.exe`, `lld-link.exe`,
`llvm-ar.exe` and `llvm-ranlib.exe` from the same LLVM distribution. Ninja can
also come from the VS developer environment. Prep fetches the OpenCV tag and
its normal configuration dependencies; it does not install compilers or change
the system environment. Source, build tree and installation live separately
under `hobl_bin\opencv_build_ninja_work`.

The Windows LLVM job uses GNU-style Clang drivers and the Windows MSVC ABI,
not `clang-cl`. On ARM64 it selects standard C++ template lookup for OpenCV
4.10.0's NEON code. On x64 the C compiler targets SSE4.1, required by the
bundled WebP C kernels; use an SSE4.1-capable x64 device. The comparison
retains each platform's historical recipe:
the macOS control still builds examples, and is not a Mac Ninja measurement.
