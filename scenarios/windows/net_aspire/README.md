# .NET Aspire Build Workload

Builds the [.NET Aspire](https://github.com/dotnet/aspire) cloud-app orchestration stack from
source at commit `23127cfd` (Aspire 17.1 dev), which includes
[microsoft/aspire#22815](https://github.com/microsoft/aspire/pull/22815). It restores, cleans, then performs a no-restore rebuild of
`Aspire.slnx` and reports build time — a large managed (.NET / MSBuild) build workload.

## What HOBL sets up (from `net_aspire_resources/net_aspire_prep.ps1`)

- winget: .NET SDK 11.0.100, .NET SDK 10, Git
- Clones `dotnet/aspire` @ `23127cfd3d0233fb92c258e9cbbb441d6fa00364` to `<drive>\aspire`. Delete an
  existing v9.4.2 checkout there first (on macOS, `/Users/Shared/hobl_bin/aspire`); otherwise prep
  fails at checkout because the old clone does not contain this commit.

## Run it standalone (Windows)

```powershell
winget install --id Microsoft.DotNet.SDK.11 --source winget --version 11.0.100
winget install --id Microsoft.DotNet.SDK.10 --source winget
winget install --id Git.Git --source winget

git clone https://github.com/dotnet/aspire.git
cd aspire
git checkout 23127cfd3d0233fb92c258e9cbbb441d6fa00364

# Timed workload
dotnet restore Aspire.slnx
dotnet clean Aspire.slnx
dotnet build Aspire.slnx --no-restore
```

## Windows Roslyn comparison

Use `net_aspire:roslyn_variant=A`, `B` or `C`. All three run the same `net_aspire_run.ps1`
and use the installed .NET SDK 11.0.100. Only the selected variant's payload is uploaded.

| Variant | Compiler | Required file under `downloads\net_aspire` on the HOBL host |
|---|---|---|
| A (default) | Stock SDK, normal MSBuild nodes | None |
| B | Stock SDK with only `VBCSCompiler.dll` temporarily replaced; normal MSBuild nodes | `VBCSCompiler.dll` |
| C | Roslyn `643def47` with the fix, private toolset and separate MSBuild node reuse | `roslyn-main.zip` |

The payloads are lab artifacts, not part of Git. B uses the SDK `297acf93` server rebuilt
with the merged [request-read change](https://github.com/dotnet/roslyn/pull/86827).
C uses the Release `tasks\netcore` contents from the same Roslyn main revision as
[Plan 22409](https://powerlab2/plan/Scenarios?PlanID=22409), not a second SDK installation.
The wrapper checks the exact artifact hashes. A vs. B measures the single-DLL change
including the rebuild; C also changes the compiler version and loading paths.

**Use B only on an exclusively reserved DUT with SDK write access.** The wrapper stops
the SDK compiler server, backs up the DLL beside it, and restores it after the loop
block, including on build failure. If the process is forcibly interrupted, run
`net_aspire_roslyn.ps1 -Variant Recover` on the DUT before releasing it. Teardown
and the next setup also check for a pending recovery. Do not remove the backup or
the `net_aspire_roslyn.pending` marker manually.

## Notes

- On ARM64, HOBL points `DOTNET_INSTALL_DIR` at the system dotnet to avoid pulling an
  x64-only legacy runtime. If `dotnet restore` complains about an old runtime, set
  `$env:DOTNET_INSTALL_DIR="C:\Program Files\dotnet"`.
- Aspire restores only from Microsoft/dnceng NuGet feeds. Default: 4 loops.
