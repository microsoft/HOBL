# .NET Aspire Build Workload

Builds the [.NET Aspire](https://github.com/dotnet/aspire) cloud-app orchestration stack from
source (tag `v17.0.0` plus [microsoft/aspire#22815](https://github.com/microsoft/aspire/pull/22815)). It restores, cleans, then performs a no-restore rebuild of
`Aspire.slnx` and reports build time — a large managed (.NET / MSBuild) build workload.

## What HOBL sets up (from `net_aspire_resources/net_aspire_prep.ps1`)

- winget: .NET SDK 11.0.100, .NET SDK 10, Git
- Clones `dotnet/aspire` @ `v17.0.0` to `<drive>\aspire_v17_playwright`, separate from the unmodified v17 and v9.4.2 checkouts.
- Applies the bundled `aspire-22815.patch` (upstream commit `23127cfd3d0233fb92c258e9cbbb441d6fa00364`) during prep on both platforms. Local Windows builds no longer provision browsers by default; CI, Codespaces and explicit overrides are preserved. No global `/p:InstallBrowsersForPlaywright=false` override is added.

## Choose the build drive (e.g. NTFS vs ReFS)

Set `net_aspire:workload_drive=E:` (also accepts `E`, `e:` and `E:\`).
The checkout moves to `E:\aspire_v17_playwright`; NuGet packages, HTTP cache, TEMP and a prep-time
copy of the discovered .NET install move to `E:\aspire_cache`. Re-run prep after changing
the installed SDKs. Each phase logs the filesystem and Dev Drive status.
HOBL scripts, logs and results stay on the original drive; build timing is unchanged.
Prep is tracked per drive (`net_aspire18_E`). An empty value or the HOBL script drive
keeps the default paths, caches and `net_aspire18` prep marker. Drive selection is Windows-only;
macOS uses `/Users/Shared/hobl_bin/aspire_v17_playwright` and prep version 18.

## Run it standalone (Windows)

```powershell
winget install --id Microsoft.DotNet.SDK.11 --source winget --version 11.0.100
winget install --id Microsoft.DotNet.SDK.10 --source winget
winget install --id Git.Git --source winget

# Run from this workload's resource directory.
$playwrightPatch = (Resolve-Path .\aspire-22815.patch).Path
git clone https://github.com/dotnet/aspire.git aspire_v17_playwright
cd aspire_v17_playwright
git checkout v17.0.0
git apply $playwrightPatch

# Timed workload
dotnet restore Aspire.slnx
dotnet clean Aspire.slnx
dotnet build Aspire.slnx --no-restore
```

## Notes

- On ARM64, HOBL points `DOTNET_INSTALL_DIR` at the system dotnet to avoid pulling an
  x64-only legacy runtime. If `dotnet restore` complains about an old runtime, set
  `$env:DOTNET_INSTALL_DIR = Split-Path -Parent (Get-Command dotnet).Source`.
- Aspire restores only from Microsoft/dnceng NuGet feeds. Default: 4 loops.
