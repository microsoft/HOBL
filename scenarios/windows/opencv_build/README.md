# OpenCV Release build: Windows and macOS

The two scenarios build [OpenCV](https://github.com/opencv/opencv) from source.
`scenario_runtime` is elapsed **build** time in seconds. Use one job per
device and tool stack, with the same full OpenCV commit for a comparison.

## Choose the source (Windows and macOS)

Set parameters under `opencv_build:` (Windows) or `mac_opencv_build:` (macOS).

| Parameter | Default | Other selections |
|---|---|---|
| `opencv_version` | `both`: resolve `4.x` and `5.x` at setup; build and report them separately | One branch, a release tag, or a full lowercase commit SHA. `4.10` selects `4.10.0`, not the latest patch. |
| `build_config` | `aligned_workload` on both platforms: build `opencv_world` and examples | `legacy`: the platform-specific historical build options |
| `modules` | `default`: keep the existing aligned workload | Comma-separated module names to include with their required dependencies, or prefix every name with `-` to exclude it from the baseline. |
| `cmake_defines` | `default`: keep the recipe and OpenCV defaults | Comma-separated public OpenCV Boolean options, e.g. `ENABLE_PRECOMPILED_HEADERS=ON,ENABLE_LTO=OFF`. |
| `build_tool` | `ninja` | Windows: `msbuild` (VS 2022 generator); macOS: `make` |
| `compiler` | Windows: `clang-cl`; macOS: `apple-clang` | Windows: `msvc`. Selecting a generator does not select a compiler. |
| `llvm_root` (Windows) | `default`: keep normal tool discovery | With `compiler=clang-cl`, select an existing local LLVM directory on the DUT. Works with Ninja and MSBuild. |
| `tuned_msbuild` (Windows) | `false`: add no scheduling properties | `true` for `aligned_workload` with `build_tool=msbuild`, for either supported compiler. Other combinations reject `true` before prep. |
| `warmup_loops`, `loops` | `0` warm-ups, `1` measured build per group | Independently choose nonnegative warm-ups and positive measured rounds. For example, `3` and `2` run **five** builds per group. |
| `part_loops` | `0`: no instrumentation or extra builds | [Compare build parts offline](#compare-build-parts-offline): collect separate diagnostic builds **after** ordinary scoring. |
| `keep_build_dirs` | `false`: remove this attempt's build directories after a successful archive | Set to `true` to keep them for inspection. Failed or interrupted runs are always kept. |
| `summary_stat` | `median` | `mean` for arithmetic mean. Select the same method before comparing jobs. |
| `workspace_volume` | `default`: use the existing DUT workspace, without a filesystem assertion | Windows: `<drive-letter>-NTFS` or `<drive-letter>-ReFS` (case-insensitive, no colon). Mac: `APFS` requires the source and build on the same local APFS volume. |

For example, `opencv_build:modules=dnn,video` builds the selected modules and
their dependencies; `mac_opencv_build:modules=-dnn,-video` disables both.
Use the **same selection** on both platforms for a comparison. Use lowercase
names from the aligned recipe that exist in every selected OpenCV revision.
Do not mix signs, repeat names, or exclude `core` (required by the version
app). Exclusions may also disable dependent modules or examples. The summary
records the requested list and `modules.txt` records the modules actually
built. An isolated module build includes its dependencies; it is not the time
that would be saved by removing that module from a parallel build.

### Override OpenCV Boolean options

Set `cmake_defines` per scenario. Names must start with `ENABLE_`, `WITH_` or
`OPENCV_` and be literal public `OCV_OPTION` or `option` declarations in the
selected revision's top-level `CMakeLists.txt`. Use `ON` or `OFF`, with no
spaces or repeated names. Omit an option to inherit it; explicit `OFF` is
different from omission. Recipe-owned settings, tool paths, CMake flags and
module selection are not accepted here. The selected compiler package and
the OpenCV product's `ENABLE_LTO` are independent.

For a revision that offers native MSVC world precompiled headers:

```
opencv_build:cmake_defines=ENABLE_PRECOMPILED_HEADERS=ON,ENABLE_WORLD_PRECOMPILED_HEADERS=ON,OPENCV_WORLD_PCH_INCLUDE_CORE=ON
```

Options are sorted for the build directory and report series. Prep checks
that the project declared the requested options as active Booleans with the
requested values; see `cmake-defines.txt` in the raw group. This checks
configuration, not compiler behavior. For an explicitly enabled native MSVC
world PCH, each clean build must also produce a world PCH and show both
creation and consumption; the optional core header must appear in the prefix
when requested. See `*_world_pch.json`. Evidence gathering is outside the timer.

Each setup fetches the requested refs on the DUT. Inner loops reuse that
selection; the next setup may see a newer branch tip. A missing ref, tool or
unsupported combination fails setup. Windows needs VS 2022 native tools, SDK,
CMake, Ninja and the selected compiler (VS ClangCL toolset for MSBuild with
Clang). For x64 `clang-cl`, only the bundled WebP SSE4.1 and AVX2 dispatch
sources receive the matching ISA flags; generic C code keeps its normal
minimum CPU requirements. On Windows ARM64, `clang-cl` uses standard template
parsing for `softfloat.cpp`. With Clang 23.1.6, affected protobuf and DNN
sources use full-width jump tables to avoid out-of-range byte offsets; their
Release optimization level and exception handling stay unchanged.
When explicitly selecting an ARM64 LLVM 24.0.0 package, both package variants
use the same source-scoped protobuf/DNN jump-table settings and the same
bundled HarfBuzz warning policy; the default tool-discovery recipe is unchanged.
macOS uses Xcode command line tools, Homebrew and CMake; the legacy
recipe also uses `ffmpeg@6`. Provisioning uses the existing scenario prep step.

For aligned Windows MSBuild builds, each warm-up and measured
`*_run.log` contains `HOBL_OPENCV_BUILD_COMMAND` with the switch value, the
prepared parallel limit `N`, and the CMake executable and argument list used.
Both settings keep `--parallel N`. Only `true` adds `/p:MultiProcCL=true`,
`/p:MultiProcMaxCount=N` and `/p:EnforceProcessCountAcrossBuilds=true`
after CMake's `--`. MSVC also receives `/p:EnableClServerMode=true`; ClangCL
does not. These are scheduling limits,
not observed worker counts. Clean, install and the build timer are unchanged.

For Windows **MSVC** warm-ups and measured builds, inspect the `link.exe`
command for the DLL or executable in `*_build.log`. MSBuild reports native
task command lines; Ninja also prints CMake's linker invocation and retains
its response files. For Ninja `@file.rsp` arguments, see the matching
`*_link_responses.log` collected after a successful build, outside the timer.
Check the explicit `/LTCG` option on the relevant link, not `/LTCGOUT`,
compiler `/GL`, a configure summary or a linker diagnostic. If the command
or required response contents are missing, the option is unconfirmed.
This only changes reporting, not optimization or scheduling; writing the
extra build output is part of the timed process. Older archives are unchanged.

## Select a Windows LLVM distribution

Set `opencv_build:llvm_root="D:\Toolchains\LLVM build"` (example path) to use
that installation's `bin\clang-cl.exe` for C and C++. Prep checks the configured
drivers against the requested path and the version reported by the executable.
Each loop rechecks its SHA-256 before building. For MSBuild the package must
also supply `bin\lld-link.exe`, `bin\llvm-lib.exe` and its builtin resource
headers. Both Visual Studio configuration and Release builds use the selected
tool paths. Selecting a package neither enables nor disables MSBuild tuning.
With tuning off, the Release command still pins the package tools; with tuning
on, it adds the same scheduling properties as for an unpinned ClangCL build.
macOS continues to use its default Apple Clang.

The scored group and any diagnostic group each archive `llvm-package.json`.
It identifies the driver and, for MSBuild, the linker, librarian and builtin
header location (with a fingerprint of `stddef.h`). An optional provisioner
receipt, `.hobl-llvm-package.json` in the LLVM root, binds `packageSha256` and
the LLVM source `revision` to `clangClSha256`; `buildConfig` and `trainingId`
can identify the publisher's build recipe. The scenario rejects inconsistent
receipts or tools changed since prep. It never infers PGO or LTO from the
directory name, a version number or a performance result. For a PGO/LTO
comparison, verify the package digest and training recipe from the provider.

## Compare build parts offline

For OpenCV `8b5e51541d6ae89aa8a122558d86cec67301eeca`, use `aligned_workload`,
an explicit workspace volume and `part_loops=1` on both platforms. Leave
`part_loops` at `0` for an ordinary build. Windows checks for a runnable DUT
Python 3.8+ and, for MSBuild, compiles and exercises a logger against the
selected MSBuild host **before warmup**. macOS uses the default Apple Clang.
The ordinary build scores are written first. A separate tree then records
diagnostic compile, archive, link and custom actions; setup, install, product
checks and diagnostic passes are not part of the scored Release build time.
Do not use the duration or energy of the entire diagnostic job as a build score.

The native diagnostic uses the same scheduling selection as the scored build.
MSBuild uses a second diagnostic pass for per-file CPU: it disables batching
and compiler-server reuse for that pass and invokes the prepared compiler once
per file. The native diagnostic retains its normal batching and scheduling.
Replay timings are labeled separately and are never added to the native wall
clock. No batch duration is divided by its source count.

Run the following on an analysis machine with Python 3.9+ using complete,
extracted passing run folders and a new output directory. Either supply one
Windows and one Mac archive, in either order, or the full five-stack matrix
(Windows MSBuild/MSVC, Ninja/MSVC and Ninja/clang-cl; Mac Make and Ninja).

```powershell
python -m scenarios.common.opencv_resources.part_compare --output C:\study\comparison C:\study\windows-run C:\study\mac-run
```

`by-seconds.csv` and `by-percent.csv` rank the positive Windows gaps by level;
`all-parts.csv` retains both signs. The delta is Windows minus Mac and the
percentage uses Mac as the denominator. `exclusions.csv` names unmatched or
incomplete inputs, missing timings and zero denominators. `stacks.csv` records
the configurations; `timeline.csv` separates native and file-replay clocks.
`scored wall` is the actual uninstrumented build wait. `module work (matched
files)` sums matched file durations; `module active (matched files)` counts
overlapping intervals only once within that module and pass. Neither is the
whole-build time one would save by removing a module.

`cpu-parts.csv` reports user, kernel and total CPU seconds, and the number of
observed and expected compiler invocations per loop. Windows uses a private
Job Object for each compiler invocation and its descendants. macOS records
waited-child CPU in each single-use compile launcher. In the MSBuild replay
only a unique single-source CL task can be charged; ambiguous matches and
unfinished process trees remain missing. Native Ninja/Make measurements are
identified separately from the MSBuild replay. The module rows sum only the
matched sources in each loop. Incomplete CPU coverage or old elapsed-only
archives leave CPU fields blank, not zero. CPU seconds across parallel tasks
can exceed the time a user waited for the build.

## Run from a lab plan

Select an authorized Windows device profile and deploy the **host checkout of
this PR**. Use the same scenario implementation on the Mac host for a
controlled comparison. The profile's checkout selects the implementation;
`opencv_version` pins the OpenCV source on the DUT. Both scenarios record
the host's `hobl_version.txt` label, or `Unknown` if unavailable, without
running Git on the host.

To select the default explicitly, use `opencv_build:build_config=aligned_workload`
on Windows or `mac_opencv_build:build_config=aligned_workload` on macOS.
Keep results for this world-and-examples build separate from earlier runs
that built individual module libraries without examples.

For a first pass, set `global:iterations=1 global:attempts=1`; use the
scenario once per row (no repeat suffix). The example rows below are for a
Windows DUT with NTFS on `C:` and ReFS on `E:`. **Use the letters mounted
on your DUT.** For example, if NTFS is on `D:` and ReFS is on `R:`, enter
`opencv_build:workspace_volume=D-NTFS` in both NTFS rows and
`opencv_build:workspace_volume=R-ReFS` in both ReFS rows. A filesystem name
alone does not select a drive. The examples pin OpenCV 4.10.0, use the shared `aligned_workload` recipe,
and request zero warm-ups and one measured Release build. Replace that SHA
in **every** row and use new report names when testing a different revision.

| Plan / scenario | Row parameters |
|---|---|
| Windows / `opencv_build` | `global:module_name=cv4_nc_ntfs opencv_build:opencv_version=71d3237a093b60a27601c20e9ee6c3e52154e8b1 opencv_build:build_tool=ninja opencv_build:compiler=clang-cl opencv_build:workspace_volume=C-NTFS` |
| Windows / `opencv_build` | `global:module_name=cv4_mm_ntfs opencv_build:opencv_version=71d3237a093b60a27601c20e9ee6c3e52154e8b1 opencv_build:build_tool=msbuild opencv_build:compiler=msvc opencv_build:workspace_volume=C-NTFS` |
| Windows / `opencv_build` | `global:module_name=cv4_nc_refs opencv_build:opencv_version=71d3237a093b60a27601c20e9ee6c3e52154e8b1 opencv_build:build_tool=ninja opencv_build:compiler=clang-cl opencv_build:workspace_volume=E-ReFS` |
| Windows / `opencv_build` | `global:module_name=cv4_mm_refs opencv_build:opencv_version=71d3237a093b60a27601c20e9ee6c3e52154e8b1 opencv_build:build_tool=msbuild opencv_build:compiler=msvc opencv_build:workspace_volume=E-ReFS` |
| Separate Mac plan / `mac_opencv_build` | `global:module_name=cv4_mac_apfs mac_opencv_build:opencv_version=71d3237a093b60a27601c20e9ee6c3e52154e8b1 mac_opencv_build:build_tool=ninja mac_opencv_build:compiler=apple-clang mac_opencv_build:workspace_volume=APFS` |

Select the four Windows rows in the intended order on the same device; submit
the Mac row separately. **The scenario parameter selects the volume, not the
report name.** With the usual DUT execution directory, the Windows work root
is `<drive-letter>:\hobl_bin\opencv_build_work`.
An explicit Windows selection places the source, build, install and
scenario-controlled scratch on that volume. It does not move the toolchain,
provisioning or result collection. No manual junction or drive switch is
needed. A missing, redirected or incorrectly formatted workspace fails.
The Mac row verifies the existing mount; it does not move or format storage.

If a row fails, open the individual run archive and read the first DUT error
in `hobl.log`, then `opencv_raw/<group>/configure.log` or the named phase
log. A final RPC exit code or the portal's total scenario duration is not a
build time. Windows checks the tools visible to the **RPC execution account**
before configuring: CMake and Git, the requested Ninja or MSBuild, and
`clang-cl` or MSVC with the native VS tools/SDK. For MSBuild + Clang also
provision the VS ClangCL toolset. For a registered LLVM installation outside
the usual locations, `LLVMInstallDir` names its root (containing `bin\clang-cl.exe`).
Prep and build use the provisioned VS instance; new scenario scripts are
staged even when installation is cached. Each build process reuses the CMake,
Git, builder and compiler locations from prep. If a tool moved, repeat prep.
Native LLVM measurements require a compiler executable for the DUT's own
architecture; producing ARM64 objects alone does not establish that.

For each passing row, retain the job/run identifier, HOBL version label, actual OpenCV SHA,
`.PASS`, `<scenario>_results.csv` and `opencv_raw` in the authorized results
store. Read `scenario_runtime` from the scenario CSV. For a selected volume,
check the per-loop `*_workspace.json` (Windows) or `*_workspace.log` and
`*_volume.plist` (Mac). Report a one-loop job as a single observation.

### Windows scratch placement and acceptance

`workspace_volume=default` inherits the process environment as before. An
explicit drive selection uses `storage_policy=selected-volume-v1`: after
loading the VS environment, version prep and **each separate loop process**
set `TEMP`, `TMP` and `TMPDIR` to `scratch\tmp` under the validated workspace.
This covers fetch, dependency setup and configure, then clean, build, install
and version verification. Windows' own temp lookup must resolve to that
writable directory. For example, if `GetTempPath2W` selects `SystemTemp` for
the SYSTEM account instead, the run stops. No global setting is rewritten.

OpenCV's `OPENCV_DOWNLOAD_PATH` is the checkout's `.cache`. CMake generates
projects and intermediates in the selected build tree (`-B`); no compiler or
MSBuild tuning is needed. The aligned recipe's pinned classic vcpkg install uses
`deps\vcpkg-<revision>` for its buildtrees, packages and installed triplet.
Its downloads and default binary cache use `deps\downloads` and `deps\archives`;
inherited binary sources are replaced with that one read/write cache, and
custom vcpkg asset mirrors are cleared for this process. The
legacy recipe does not prepare this package. This is placement of **controlled
directories**, not a trace or guarantee of all OS, service or third-party I/O.

For acceptance, check `opencv_raw/<group>/configuration.txt` for `storage_policy`,
`workspace_volume`, `workspace_volume_id`, `prep_os_temp` and `prep_temp_volume_id`.
In **every** `warmup_*_build_storage.json` and `measured_*_build_storage.json`,
match `requested_volume_id` to the prep ID and to `paths.*.volume_id`. Inspect
`source`, `build`, `TEMP`, `TMP`, `TMPDIR`, `os_temp`, `cmake_files`, `download_cache`
and, for aligned builds, `vcpkg_*` and `openexr_dir`. `volumes[id]` gives the
filesystem and Dev Drive query evidence; ReFS alone does not establish trust.
Explicit placement fails before timing on an unresolved or mismatched destination.
Default receipts remain observational: unresolved paths have `unavailable_reason`.

For an **old ReFS vs new ReFS** control, keep the same device, selected volume,
full source SHA, recipe, product inventory, generator/compiler versions and flags,
job count, power state, cache conditions, warm-ups, measured loops and statistic. Use separate report
names. Older explicit-volume runs have no `storage_policy` and inherited temp;
check their actual `TEMP`/`TMP` IDs rather than assuming they were on the OS disk.
The new policy changes the group and `opencv_report_series`, not the timer: only
the Release build is timed. Prep, storage checks, clean, install and verify are
excluded. Compare the workload evidence below before interpreting a timing difference.

## Compare the same work

Both platforms use [the same `aligned_workload` recipe](../../common/opencv_resources/recipes.cmake):
`BUILD_opencv_world=ON` combines the participating modules into a shared
`opencv_world` library, and `BUILD_EXAMPLES=ON` builds the examples whose
dependencies are available. The version app remains enabled; tests and language
bindings remain disabled. All aligned builds turn off the optional **KleidiCV**
HAL; otherwise ARM64 builds can select different third-party kernels even with
the same module list. They also disable SDK discovery for the **OpenCL interop
example**: `WITH_OPENCL=OFF` alone does not stop that sample from finding an
installed SDK (including Apple's framework). Other examples remain enabled.
Both platforms build the OpenEXR image codec against the same external OpenEXR
release (3.5.2). Before configuring OpenCV, setup downloads a pinned vcpkg checkout
and prepares a static OpenEXR package for the selected architecture under
`opencv_build_work/deps`. The first setup needs network access, Git, the native
C++ build tools and disk space for the dependencies. Subsequent setups on that
workspace reuse the installation. Only the OpenCV build is timed; the dependency
build, OpenCV clean and Windows install are outside that interval.

Both platforms also build the Orbbec depth-camera backend. Windows uses the
Windows SDK's Media Foundation transport; macOS uses the Orbbec SDK selected
and checksum-verified by the pinned OpenCV source. Its first setup needs network
access to that package as well. This enables the same camera feature, not the
same transport source files. A camera is not needed to build or check the version
program. A missing required codec or camera backend fails setup before timing.

Only the portable `opencv_version` app is selected on both platforms. On
Windows the aligned recipe builds it from OpenCV's own source and app helper,
without generating or installing the additional `opencv_version_win32` executable.
The historical Windows recipe keeps the upstream version targets.
The selected OpenCV revision and enabled modules
determine the actual example targets; check `targets.txt` before comparing times.
Both platforms pass a logical-CPU-count parallel job limit to CMake, not a count of busy cores.

For OpenCV 5.x on Windows ARM64, aligned Ninja asks OpenCV for the same
separate `opencv_world_NEON` dispatch target as Visual Studio. This groups
existing compilations; it adds no second copy of the kernels. The
[pinned upstream MLAS rule](https://github.com/opencv/opencv/blob/8b5e51541d6ae89aa8a122558d86cec67301eeca/3rdparty/mlas/CMakeLists.txt#L101-L107)
accepts only MSVC on Windows. For that rule the aligned clang-cl build uses
the same vendored MLAS C++ sources and both Windows assembly kernels, with
clang-cl as the C++ compiler and the VS ARM64 assembler (`armasm64.exe`).
They link into `opencv_world`; a build with upstream clang-cl support uses
the upstream target instead. No OpenCV checkout is patched. These choices do
not apply to `legacy`; do not pool older aligned results with this workload.

For each fixed OpenCV commit, configure these three jobs separately. Replace
`<sha>` with the same full SHA. A short, distinct `global:module_name` per
configuration makes the study easier to read; reuse the name for independent
repeats. Include the run type and dot when checking Excel's 31-character limit.

| Device | Example job parameters |
|---|---|
| Windows with Ninja + clang-cl | `global:module_name=cv4_wnc opencv_build:opencv_version=<sha>` |
| Mac with Ninja + Apple Clang | `global:module_name=cv4_mnc mac_opencv_build:opencv_version=<sha>` |
| Same Windows device with MSBuild + MSVC | `global:module_name=cv4_wmm opencv_build:opencv_version=<sha> opencv_build:build_tool=msbuild opencv_build:compiler=msvc` |

Compare the first two for the **device + OS** contrast at a similar tool
stack. Compare the Windows jobs for the **whole tool-stack** contrast. To
isolate just one choice, keep the compiler fixed when switching generators,
or keep the generator fixed when changing compilers. Use a fresh name for
a different source, recipe, stack, statistic or loop protocol. Alternate the
order of same-machine A/B runs and include repeated baseline A/A jobs.

**Check the actual workload before interpreting the time.** Under
`opencv_raw/<group>/`, compare `modules.txt` (enabled OpenCV modules),
`targets.txt` (Release libraries, object libraries and programs),
`CMakeCache.txt` and `configure.log` (detected dependencies and options).
`toolchains.json` identifies the actual C/C++ compilers and versions;
`configuration.txt` records the generator, build tool/version and job limit.
The host CSV includes a `workload_id` over the module and target inventories.
Different values mean the **inventories differ**. An extra executable is
additional work, but an extra CMake object-library target does not necessarily
mean more source files were compiled.
For example, [OpenCV 4.10.0's CPU dispatch rules](https://github.com/opencv/opencv/blob/71d3237a093b60a27601c20e9ee6c3e52154e8b1/cmake/OpenCVCompilerOptimizations.cmake#L786-L819)
use object libraries for Visual Studio and can attach flags to individual
files for Ninja. Inspect the compiled sources and dispatch settings before
interpreting that difference. Matching inventories alone do not establish
identical implementations, dependencies or CPU instructions.

**From the lab results page:** select the individual scenario result on each
device. Extract the two passing run folders into an approved analysis location,
keeping each folder's `.PASS`, scenario CSV and `opencv_raw` together. From
the HOBL checkout on the analysis machine, pass those folders to the checker:

```powershell
$windowsRun = 'D:\lab-results\cv4_nc_ntfs_000'   # replace with the extracted Windows result
$macRun = 'D:\lab-results\cv4_mac_apfs_000'      # replace with the extracted Mac result
python -m scenarios.common.opencv_resources.compare $windowsRun $macRun
```

For a single-version row the checker selects its group. For `opencv_version=both`
it lists the refs and corresponding `opencv_raw/<group>` paths; rerun with the
desired group on each side. Neither a remote desktop session nor a copy of the
DUT build tree is needed. A study workbook or a pair of CSVs alone cannot
establish that the same work was selected.

The checker displays both HOBL version labels as provenance and verifies the
OpenCV commit, successful loop protocol and archive digests in the scenario CSV.
Review changes to the timing method when comparing different host versions.
It compares enabled modules, Release
targets and compiled source paths **with their target, language and occurrence
count**. It distinguishes sources moving between targets from sources absent
on one side. When comparing older archives, a Windows-only
`opencv_version_win32` is reported as additional work, not waived.

Two files in each complete `aligned_workload` group explain what CMake configured
and what the completed build left on disk:

| File in `opencv_raw/<group>` | How to interpret it |
|---|---|
| `compile-inputs.json` | Each target's compiled units and CMake compile groups. A unit's `compileGroupIndex` selects its language, command fragments and definitions. Source/build paths are compared relative to each DUT's roots. Headers are not counted as separate compilations. |
| `generated-inputs.json` | SHA-256 of each declared generated or build-tree compilation input, taken **after all groups finish timing**. A build rule may create a file absent at configure time. Missing or out-of-tree content has no verified digest. No source body or object file is copied. |

Compiler fragments and definitions can legitimately differ across tool stacks.
When they differ, the checker returns a nonzero status and shows an example
for review; different spelling alone is not a measured cost. Missing receipts,
different source membership, or unverified/different generated bytes also
prevent a matched verdict. Individual valid times remain useful. Even a match
is not a trace of every compiler command, header or intermediate state during
every loop.

## Replay a historical recipe

The historical Windows recipe selects `opencv_world`, the VS generator and
its default parallelism. The historical Mac recipe builds examples and uses
parallel Make. For the workload options at HOBL `b31b5a5`, explicitly select
**both the recipe and the tools**, as well as the historical source:

```text
opencv_build:opencv_version=4.10.0 opencv_build:build_config=legacy opencv_build:build_tool=msbuild opencv_build:compiler=msvc
mac_opencv_build:opencv_version=4.10.0 mac_opencv_build:build_config=legacy mac_opencv_build:build_tool=make mac_opencv_build:compiler=apple-clang
```

The same source also works with `aligned_workload`. Setup isolates build directories
by source and configuration under `hobl_bin/opencv_build_work`. A recipe replays workload settings,
not the hardware, tool versions or power state of an old measurement.

On Windows and macOS, HOBL removes only this attempt's `b-...` directories
(including separate diagnostic builds) after the host records `.PASS` and
collects the results. A failed loop, disabled collection or missing archive
receipt leaves the trees in place. To keep even a successful build, set
`opencv_build:keep_build_dirs=true` or `mac_opencv_build:keep_build_dirs=true`.
Retries use a free directory instead of overwriting a retained one. Source
checkouts, shared dependencies, logs, archived results and pre-existing
builds are not cleanup targets. Cleanup is outside the build timer.

## From each loop to Excel

Each loop checks clean, times only the Release build, then checks the version
program (after untimed installation on Windows). Clean removes build products,
not the OS file cache. Each warm-up and measured round has its own JSON
receipt under `opencv_raw/<group>/`, plus phase logs from the DUT. The run
directory, ref/SHA, device, recipe, tools, HOBL version label, phase, index,
elapsed time (if available) and failures identify each sample.

The host writes **one** `<scenario>_results.csv` in the run directory before
report callbacks. All requested warm-ups must pass. Only successful measured rounds contribute. Each group has
its selected statistic, min/max seconds, warm-up/measured/valid counts and the
raw directory. `warmup_loops` and `valid_warmup_loops` distinguish requested
and successful warm-ups; `loops` and `valid_loops` do the same for measured
builds. With a failed warm-up or no valid measured builds, the group's score,
range and platform timing metrics are `NA`; counts and raw samples are kept
and the job fails. Interrupted RPCs abort explicitly; partial receipts
are diagnostic data. Standard study reports include passing jobs.

A single version keeps the canonical metric names, including `build_time`
on Windows or `build_real` and CPU times on macOS. Multi-version jobs prefix
metrics with ref, configuration ID and statistic. The standard `run_report`
rolls up the run CSV without reading loop receipts. A report name never
prevents the scenario from running: each run keeps its requested name,
directory and result. The CSV's `opencv_report_series` identifies the device,
configuration and prepared workload, not the run index or HOBL version.

At study-report time, same-name repeats with the same series get the normal
average of **independent run summaries**. If different series share a name
(or a peer lacks a usable identifier), the Excel export keeps the individual
run columns and marks the combined result **Mixed configurations** instead.
The JSON study report keeps the runs, omits the ambiguous scorecard entry
and omits the overall HOBL score if it depends on that entry. Use distinct
names when a separate average for each configuration is wanted.
