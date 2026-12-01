# OpenCV Release build: Windows and macOS

The two scenarios build [OpenCV](https://github.com/opencv/opencv) from source.
`scenario_runtime` is elapsed **build** time in seconds. Use one job per
device and tool stack, with the same full OpenCV commit for a comparison.

## Choose the source (Windows and macOS)

Set parameters under `opencv_build:` (Windows) or `mac_opencv_build:` (macOS).

| Parameter | Default | Other selections |
|---|---|---|
| `opencv_version` | `both`: resolve `4.x` and `5.x` at setup; build and report them separately | One branch, a release tag, or a full lowercase commit SHA. `4.10` selects `4.10.0`, not the latest patch. |
| `build_config` | `compare` on both platforms | `legacy`: the platform-specific historical build options |
| `build_tool` | `ninja` | Windows: `msbuild` (VS 2022 generator); macOS: `make` |
| `compiler` | Windows: `clang-cl`; macOS: `apple-clang` | Windows: `msvc`. Selecting a generator does not select a compiler. |
| `warmup_loops`, `loops` | `0` warm-ups, `1` measured build per group | Independently choose nonnegative warm-ups and positive measured rounds. For example, `3` and `2` run **five** builds per group. |
| `summary_stat` | `median` | `mean` for arithmetic mean. Select the same method before comparing jobs. |
| `hobl_commit` | Read the host HOBL checkout's HEAD | On a packaged host without Git metadata, supply the deployed HOBL commit SHA. |

Each setup fetches the requested refs on the DUT. Inner loops reuse that
selection; the next setup may see a newer branch tip. A missing ref, tool or
unsupported combination fails setup. Windows needs VS 2022 native tools, SDK,
CMake, Ninja and the selected compiler (VS ClangCL toolset for MSBuild with
Clang). macOS uses Xcode command line tools, Homebrew and CMake; the legacy
recipe also uses `ffmpeg@6`. Provisioning uses the existing scenario prep step.

## Compare the same work

Both platforms read [the same compare recipe](../../common/opencv_resources/recipes.cmake):
native modules available in the selected OpenCV revision, separate shared
libraries, the version app, bundled dependencies where requested, no examples,
tests or language bindings. Both pass a logical-CPU-count parallel job limit to
CMake. This is the requested build concurrency, **not** a count of busy cores.

For each fixed OpenCV commit, configure these three jobs separately. Replace
`<sha>` with the same full SHA. Give each configuration a short, distinct
`global:module_name` in the same study; reuse that name for independent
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
Different values mean **different workloads**: list the differences before
reporting a ratio. For example, OpenCV adds `opencv_version_win32` on Windows;
CPU dispatch objects and platform backends can also differ. Matching inventories
do not establish identical implementation, dependencies or CPU instructions.

## Replay a historical recipe

The historical Windows recipe selects `opencv_world`, the VS generator and
its default parallelism. The historical Mac recipe builds examples and uses
parallel Make. For the workload options at HOBL `b31b5a5`, explicitly select
**both the recipe and the tools**, as well as the historical source:

```text
opencv_build:opencv_version=4.10.0 opencv_build:build_config=legacy opencv_build:build_tool=msbuild opencv_build:compiler=msvc
mac_opencv_build:opencv_version=4.10.0 mac_opencv_build:build_config=legacy mac_opencv_build:build_tool=make mac_opencv_build:compiler=apple-clang
```

The same source also works with `compare`. Setup isolates build directories
by source and configuration under `hobl_bin/opencv_build_work`; budget disk
space for each distinct configuration. A recipe replays workload settings,
not the hardware, tool versions or power state of an old measurement.

## From each loop to Excel

Each loop checks clean, times only the Release build, then checks the version
program (after untimed installation on Windows). Clean removes build products,
not the OS file cache. Each warm-up and measured round has its own JSON
receipt under `opencv_raw/<group>/`, plus phase logs from the DUT. The run
directory, ref/SHA, device, recipe, tools, HOBL revision, phase, index,
elapsed time (if available) and failures identify each sample.

The host writes **one** `<scenario>_results.csv` in the run directory before
report callbacks. Only successful measured rounds contribute. Each group has
its selected statistic, min/max seconds, warm-up/measured/valid counts and the
raw directory. With zero valid samples, the three times are `NA`, the count is
zero and the job fails. Interrupted RPCs abort explicitly; partial receipts
are diagnostic data. Standard study reports include passing jobs.

A single version keeps the canonical metric names, including `build_time`
on Windows or `build_real` and CPU times on macOS. Multi-version jobs prefix
metrics with ref, configuration ID and statistic. The standard `run_report`
rolls up the run CSV without reading loop receipts. Excel's `Average` averages
**independent run summaries** sharing a report name. For example, two run
medians of 12 and 24 seconds produce 18 seconds there. Run unlike jobs under
different names, including when scheduling them concurrently.
