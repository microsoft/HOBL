# OpenCV 4.10.0 Windows Ninja/LLVM baseline

On the PR checkout, use the four Windows rows below in the same plan. Each
reserved `global:module_name` selects the indicated workspace during both prep
and run. No junction, drive swap, or extra scenario parameter is needed.

| Device and tool stack | Workspace | HOBL checkout | Scenario | Exact `global:module_name` |
|---|---|---|---|---|
| Windows N1X, MSBuild + MSVC | NTFS (`C:`) | This PR | `opencv_build` | `cv_ms_ntfs` |
| Same N1X, MSBuild + MSVC | ReFS (`E:`) | Same PR head | `opencv_build` | `cv_ms_refs` |
| Same N1X, Ninja + LLVM | NTFS (`C:`) | This PR | `opencv_build_ninja` | `cv_nj_ntfs` |
| Same N1X, Ninja + LLVM | ReFS (`E:`) | Same PR head | `opencv_build_ninja` | `cv_nj_refs` |
| Mac M5 Pro, default Make / system compiler | APFS | Unmodified [main `b31b5a5`](https://github.com/microsoft/HOBL/commit/b31b5a512a0587f7df4b52d7685f65363ec7be3a) | `mac_opencv_build` | `cv_mac_apfs` (report name only) |

Run each placement once for the initial baseline: set `global:iterations=1`
and the selected scenario's `loops=1`. Use the scenario name without a `*N`
repeat suffix and keep `global:attempts=1`. This schedules five builds total.
Use the distinct `global:module_name` above. Record the single `scenario_runtime`
(Windows `build_time`, macOS `build_real`) in seconds with its internal job ID
and archive. Label it a single observation (`n=1`), not a multi-run mean.
Compare ReFS against NTFS within each Windows stack. If reporting a Mac
comparison, label `100 * (Windows seconds / APFS seconds - 1)` as descriptive.
Match revisions, tool versions and concurrency within each Windows pair;
record run order and cache policy. The new Windows job retains the Windows feature flags
and times the clean Release build of [OpenCV 4.10.0](https://github.com/opencv/opencv/tree/71d3237a093b60a27601c20e9ee6c3e52154e8b1).
Clean, installation and running the installed version program are outside the
timer. `opencv_build_ninja_results.csv` contains the main scenario's metric
keys; use `build_time` or `scenario_runtime` in seconds.

### Automatic Windows workspace placement

This comparison moves the OpenCV source, source-local download cache, build
tree (objects and libraries) and installation together. Keep the toolchain,
SDK, environment (including TEMP/TMP) and HOBL log location fixed within each
Windows pair. Record their paths, cache state, device/power profile, storage
backing (physical disk or VHDX) and Dev Drive/Defender mode if applicable.
Do not move just the result archive. These are **workspace placements**, not
a full toolchain relocation or an isolated filesystem speedup.

| Windows scenario | NTFS work root | ReFS work root | Build subdirectory |
|---|---|---|---|
| `opencv_build` | `C:\opencv` | `E:\opencv` | `build_msvc` |
| `opencv_build_ninja` | `C:\hobl_bin\opencv_build_ninja_work` | `E:\hobl_bin\opencv_build_ninja_work` | `build` |

Both named NTFS rows require a fixed NTFS volume on C:; both named ReFS rows
require a fixed ReFS volume on E:. The scenarios reject a missing or wrong
volume and redirected work roots. Prep markers and CMake caches are separate
per scenario and placement. If a previously prepared tree disappears it must
be prepared again. HOBL still stages scripts and collects logs on its normal
drive; the profile's HOBL checkout path is not a workspace selector.

The [volume check](Get-OpenCvWorkspaceVolume.ps1) runs before timing and
after installation. Each successful named row archives a local
`<scenario>_workspace.json` beside the normal metrics. The MSBuild recipe
and timer remain those from main, but label these automatic jobs with the
**PR revision actually run**. If an unchanged-main checkout is required for
provenance, run it separately: that revision does not implement these labels. On
macOS record the mounted volume and filesystem for the actual source and
build paths (e.g. `df` and `diskutil info`) and confirm APFS before reporting.
Keep individual measurements, summaries, comparisons, job IDs and result
artifacts in the authorized internal lab tracker. Public PRs document the
scenario and procedure only; do not post test data, logs, screenshots or
internal result links in PR descriptions, comments, commits or attachments.

### Ninja job prerequisites

Git, PowerShell 7, CMake 4.1.1, Ninja, a VS 2022
native C++ installation with the Windows SDK, and an approved native LLVM
distribution for the DUT. Prep and run prefer the HOBL process's existing
PATH, then search the machine and execution account's persisted PATH and the
standard `CMake\bin` and `LLVM\bin` directories under Program Files.
Supply `clang.exe`, `clang++.exe`, `lld-link.exe`,
`llvm-ar.exe` and `llvm-ranlib.exe` from the same LLVM distribution. Ninja can
also come from the VS developer environment. Prep fetches the OpenCV tag and
its normal configuration dependencies; it does not install compilers or change
the system environment. The selected volume holds the source, build and installation.

The Windows LLVM job uses GNU-style Clang drivers and the Windows MSVC ABI,
not `clang-cl`. On ARM64 it selects standard C++ template lookup for OpenCV
4.10.0's NEON code. On x64 the C compiler targets SSE4.1, required by the
bundled WebP C kernels; use an SSE4.1-capable x64 device. The comparison
retains each platform's historical recipe:
the macOS control still builds examples, and is not a Mac Ninja measurement.
