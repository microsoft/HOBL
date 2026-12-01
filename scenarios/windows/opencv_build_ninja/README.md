# OpenCV 4.10.0 Windows Ninja/LLVM baseline

Select `opencv_build_ninja` on a Windows DUT for a separate, opt-in measurement.
The existing Windows and macOS scenarios keep their main-branch behavior.

| Device and tool stack | Workspace | HOBL checkout | Scenario | Example short report name |
|---|---|---|---|---|
| Windows N1X, MSBuild + MSVC | NTFS (`C:`) | Unmodified [main `b31b5a5`](https://github.com/microsoft/HOBL/commit/b31b5a512a0587f7df4b52d7685f65363ec7be3a) | `opencv_build` | `cv_ms_ntfs` |
| Same N1X, MSBuild + MSVC | ReFS (`E:`) | Same unmodified main | `opencv_build` | `cv_ms_refs` |
| Same N1X, Ninja + LLVM | NTFS (`C:`) | This PR | `opencv_build_ninja` | `cv_nj_ntfs` |
| Same N1X, Ninja + LLVM | ReFS (`E:`) | Same PR head | `opencv_build_ninja` | `cv_nj_refs` |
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

On the N1X test machine, **`C:` is the NTFS workspace and `E:` is the ReFS
workspace**. The Windows scenarios still open their usual paths on `C:`. For
NTFS, let prep use those paths directly. For ReFS, stage only the indicated
work root as a directory junction to its empty `E:` backing directory before
prep. Leave the HOBL scripts and logs on `C:`.

| Windows scenario | Path HOBL opens (also the NTFS work root) | ReFS backing directory | Build subdirectory |
|---|---|---|---|
| `opencv_build` (main) | `C:\opencv` | `E:\opencv` | `build_msvc` |
| `opencv_build_ninja` | `C:\hobl_bin\opencv_build_ninja_work` | `E:\hobl_bin\opencv_build_ninja_work` | `build` |

Use the corresponding line only on a fresh, approved ReFS profile with the
empty backing directory prepared, the logical work root absent and no cached
prep marker for that scenario. Do not replace an existing checkout or junction.

```powershell
New-Item -ItemType Junction -Path 'C:\opencv' -Target 'E:\opencv'
New-Item -ItemType Junction -Path 'C:\hobl_bin\opencv_build_ninja_work' -Target 'E:\hobl_bin\opencv_build_ninja_work'
```

Copy [Get-OpenCvWorkspaceVolume.ps1](Get-OpenCvWorkspaceVolume.ps1) to the DUT
as an **external, read-only** check for either checkout. For example, after prep:

```powershell
.\Get-OpenCvWorkspaceVolume.ps1 -BuildDirectory 'C:\opencv\build_msvc' -ExpectedFileSystem ReFS
```

Save the JSON with the run; repeat with `-AfterInstall` to check the installed
version executable. Check that the resolved workspace paths are on `E:` for
ReFS, or on `C:` with `-ExpectedFileSystem NTFS` for the control. On
macOS record the mounted volume and filesystem for the actual source and
build paths (e.g. `df` and `diskutil info`) and confirm APFS before reporting.
Keep individual measurements, summaries, comparisons, job IDs and result
artifacts in the authorized internal lab tracker. Public PRs document the
scenario and procedure only; do not post test data, logs, screenshots or
internal result links in PR descriptions, comments, commits or attachments.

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
