# .NET Aspire Build Workload

Builds the [.NET Aspire](https://github.com/dotnet/aspire) cloud-app orchestration stack from
source (tag `v9.4.2`). It restores, cleans, then performs a no-restore rebuild of
`Aspire.slnx` and reports build time — a large managed (.NET / MSBuild) build workload.

## What HOBL sets up (from `net_aspire_resources/net_aspire_prep.ps1`)

- winget: .NET SDK 10 preview, .NET SDK 8, Git
- Clones `dotnet/aspire` @ `v9.4.2` to `<drive>\aspire`

## Choose the Windows workload drive

To compare the same build on NTFS and ReFS, set the DUT volume in the study profile:

```ini
[net_aspire]
workload_drive = E:
```

Or pass `net_aspire:workload_drive=E:` to an existing HOBL invocation.
The selected drive must already be mounted and writable; HOBL does not format it.
The checkout and its build outputs use `E:\hobl_workloads\net_aspire\aspire`.
NuGet package, HTTP and plugin caches, .NET CLI home, and temporary files also use
scenario-private directories under `E:\hobl_workloads\net_aspire`.
The installed .NET SDK, HOBL scripts, logs, CSV and trace results remain in their
original locations. Clean, restore and build commands and timing are unchanged:
only `dotnet build --no-restore` is timed.

Prep state is keyed by drive letter and volume identity, with a success receipt
inside the checkout. Selecting a new or reformatted volume triggers prep without
invalidating the existing default-drive prep. Run and teardown use the same paths;
teardown preserves the checkout and caches. A missing, changed or unwritable volume
fails explicitly instead of falling back to another drive.
Selected-drive prep enables repository-local Git long-path support and keeps the
original clone-then-checkout flow and `v9.4.2` tag. If an earlier failed clone left
an incomplete checkout, rename that checkout to keep a backup before retrying prep;
prep never force-resets it.
Omit `workload_drive` to retain the original `<script drive>\aspire` checkout,
environment/cache defaults and prep marker. No global prep-version bump is needed.
macOS is unchanged.

## Run it standalone (Windows)

```powershell
winget install --id Microsoft.DotNet.SDK.Preview --source winget --version 10.0.100-preview.5.25277.114
winget install --id Microsoft.DotNet.SDK.8 --source winget
winget install --id Git.Git --source winget

git clone https://github.com/dotnet/aspire.git
cd aspire
git checkout v9.4.2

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
