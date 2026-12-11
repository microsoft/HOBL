# .NET Aspire Build Workload

Builds the [.NET Aspire](https://github.com/dotnet/aspire) cloud-app orchestration stack from
source (tag `v17.0.0`). It restores, cleans, then performs a no-restore rebuild of
`Aspire.slnx` and reports build time — a large managed (.NET / MSBuild) build workload.

## What HOBL sets up (from `net_aspire_resources/net_aspire_prep.ps1`)

- winget: .NET SDK 11.0.100, .NET SDK 10, Git
- Clones `dotnet/aspire` @ `v17.0.0` to `<drive>\aspire_v17` (separate from the v9.4.2 checkout in `<drive>\aspire`)

## Run it standalone (Windows)

```powershell
winget install --id Microsoft.DotNet.SDK.11 --source winget --version 11.0.100
winget install --id Microsoft.DotNet.SDK.10 --source winget
winget install --id Git.Git --source winget

git clone https://github.com/dotnet/aspire.git aspire_v17
cd aspire_v17
git checkout v17.0.0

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
  the NuGet global-packages folder and the dotnet install from Microsoft Defender in each
  run, and removes them right after the timed build (teardown removes any left by an
  interrupted run). Requires an elevated session; paths already excluded are left unchanged.
