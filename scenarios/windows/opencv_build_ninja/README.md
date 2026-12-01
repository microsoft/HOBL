# OpenCV 4.10.0 Windows Ninja/LLVM baseline

Select `opencv_build_ninja` on a Windows DUT for a separate, opt-in measurement.
The existing Windows and macOS scenarios keep their main-branch behavior.

| Job | HOBL revision | Scenario to select | Build tools |
|---|---|---|---|
| Windows control | Unmodified main [b31b5a5](https://github.com/microsoft/HOBL/commit/b31b5a512a0587f7df4b52d7685f65363ec7be3a) | `opencv_build` | VS 2022 / MSBuild + MSVC |
| Windows Ninja | This branch, same Windows device | `opencv_build_ninja` | Ninja + LLVM `clang`/`clang++` and LLD |
| macOS control | The same unmodified main commit | `mac_opencv_build` | Default Make / system compiler (normally Apple Clang) |

Use the existing device profiles; start each job separately and retain its HOBL
run ID. Leave the default one loop per job. For repeated independent runs use
the usual HOBL iterations. The new Windows job retains the Windows feature flags
and times the clean Release build of [OpenCV 4.10.0](https://github.com/opencv/opencv/tree/71d3237a093b60a27601c20e9ee6c3e52154e8b1).
Clean, installation and running the installed version program are outside the
timer. `opencv_build_ninja_results.csv` contains the main scenario's metric
keys; use `build_time` or `scenario_runtime` in seconds.

**Ninja job prerequisites:** Git, PowerShell 7, CMake 4.1.1, Ninja, a VS 2022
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
