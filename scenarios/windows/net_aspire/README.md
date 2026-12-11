# .NET Aspire Build Workload

Builds the [.NET Aspire](https://github.com/dotnet/aspire) cloud-app orchestration stack from
source at commit `23127cfd`, the merge of [microsoft/aspire#22815](https://github.com/microsoft/aspire/pull/22815)
on `main` (Aspire 17.1 dev). It restores, cleans, then performs a no-restore rebuild of
`Aspire.slnx` and reports build time — a large managed (.NET / MSBuild) build workload.

## What HOBL sets up (from `net_aspire_resources/net_aspire_prep.ps1`)

- winget: .NET SDK 11.0.100, .NET SDK 10, Git
- Clones `dotnet/aspire` @ `23127cfd3d0233fb92c258e9cbbb441d6fa00364` to `<drive>\aspire_pr22815`,
  separate from the v17.0.0 (`aspire_v17`) and v9.4.2 (`aspire`) checkouts.
- That PR makes Playwright browser provisioning opt-in for local Windows builds. No release tag
  contains it yet (v17.0.1 does not). The commit is 325 commits after v17.0.0, so results are not
  directly comparable to v17.0.0; its parent `3c873095` is the matching baseline without the PR.

## Choose the build drive (e.g. NTFS vs ReFS)

Set `net_aspire:workload_drive=E:` (also accepts `E`, `e:` and `E:\`).
The checkout moves to `E:\aspire_pr22815`; NuGet packages, HTTP cache and TEMP move to `E:\aspire_cache`.
The .NET SDK stays in its system install location. Each phase logs the filesystem and Dev Drive status.
HOBL scripts, logs and results stay on the original drive; build timing is unchanged.
Prep is tracked per drive (`net_aspire20_E`). An empty value or the HOBL script drive
keeps the default paths, caches and `net_aspire20` prep marker. Drive selection is Windows-only;
macOS uses `/Users/Shared/hobl_bin/aspire_pr22815` and prep version 19.

## Compare with Playwright browser install (Windows)

Set `net_aspire:playwright_browsers=1` to restore the local Windows default from Aspire v17.0.0, which
microsoft/aspire#22815 removed: `Aspire.Dashboard.Playwright.Tests`, `Aspire.Hosting.Testing.Tests`,
`Aspire.Playground.Tests` and `Aspire.Templates.Tests` run the browser installer after build.
The build loads `net_aspire_resources/net_aspire_playwright_browsers.targets` through
`-p:CustomAfterMicrosoftCommonTargets`. A global `-p:InstallBrowsersForPlaywright=true` is not used
because it would also enable `Aspire.EndToEnd.Tests`, which did not install browsers in v17.0.0.
The first build also downloads Chromium, so compare later loops. The default `0` leaves the build
command unchanged (no install). No re-prep is needed.

## Select protobuf/gRPC codegen tools (Windows)

Set `net_aspire:protobuf_tools_cpu` to choose the `protoc` and `grpc_csharp_plugin` used by the timed
build only; clean and restore are unchanged. Aspire at this commit restores Grpc.Tools 2.83.0, which
bundles only `windows_x86` and `windows_x64` tools.

| Value | Timed build argument | Tools |
|---|---|---|
| `default` | none | Grpc.Tools auto-selection: x64 on x64 Windows, x86 (emulated) on Windows ARM64 |
| `x86` / `x64` | `-p:Protobuf_ToolsCpu=<value>` | Bundled tools from the restored package; both are emulated on Windows ARM64 |
| `arm64` | `-p:Protobuf_ProtocFullPath=...` and `-p:gRPC_PluginFullPath=...` | Separately staged native Windows ARM64 tools |

For `arm64`, extract the Grpc.Tools 2.86.0 Windows ARM64 codegen bundle so that `protoc.exe` and
`grpc_csharp_plugin.exe` are directly under `<script drive>\hobl_bin\grpc-tools-arm64\2.86.0` on the DUT,
even when `workload_drive` is set. The run script rejects missing or non-ARM64 executables before clean
and restore. The tools are 2.86.0 while the restored package is 2.83.0, so the comparison also changes
the tool version. The NuGet cache, `global.json` and system environment are not modified.

Before comparing timings, use `binlog=1` to confirm the actual tool paths and that the generated C# files
are equivalent, then measure both groups with `binlog=0` and otherwise identical options. Standalone runs
accept `-protobufToolsCpu x86|x64|arm64`. No re-prep is needed.

## Run it standalone (Windows)

```powershell
winget install --id Microsoft.DotNet.SDK.11 --source winget --version 11.0.100
winget install --id Microsoft.DotNet.SDK.10 --source winget
winget install --id Git.Git --source winget

git clone https://github.com/dotnet/aspire.git aspire_pr22815
cd aspire_pr22815
git checkout 23127cfd3d0233fb92c258e9cbbb441d6fa00364

# Timed workload
dotnet restore Aspire.slnx
dotnet clean Aspire.slnx
dotnet build Aspire.slnx --no-restore
```

## Notes

- On ARM64, HOBL points `DOTNET_INSTALL_DIR` at the system dotnet to avoid pulling an
  x64-only legacy runtime. If `dotnet restore` complains about an old runtime, set
  `$env:DOTNET_INSTALL_DIR="C:\Program Files\dotnet"`.
- Aspire restores only from Microsoft/dnceng NuGet feeds. Default: 4 loops.
- Experiment: `net_aspire:defender_exclusion=1` temporarily excludes the Aspire checkout,
  the NuGet global-packages folder (on the workload drive when `workload_drive` is set) and the
  dotnet install from Microsoft Defender in each run, and removes them right after the timed build
  (the next run or teardown removes any left by an interrupted run). Requires an elevated session;
  exclusions that already exist are left unchanged. `defender_exclusion=2` also adds process
  exclusions for the active SDK's build processes (`dotnet.exe`, `MSBuild.exe`,
  `Roslyn\bincore\VBCSCompiler.exe` and `csc.exe`). The default `0` changes nothing. No re-prep is needed.
