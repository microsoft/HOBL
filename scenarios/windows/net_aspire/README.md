# .NET Aspire Build Workload

Builds the [.NET Aspire](https://github.com/dotnet/aspire) cloud-app orchestration stack from
source (tag `v9.4.2`). It restores, cleans, then performs a no-restore rebuild of
`Aspire.slnx` and reports build time — a large managed (.NET / MSBuild) build workload.

## What HOBL sets up (from `net_aspire_resources/net_aspire_prep.ps1`)

- winget: .NET SDK 10 preview by default (.NET SDK 11.0.100 for selected-drive runs), .NET SDK 8, Git
- Clones `dotnet/aspire` @ `v9.4.2` to `<drive>\aspire`

## Isolated .NET 11 experiment on a selected drive

To run the Aspire build with .NET SDK **11.0.100** on an existing DUT volume, set:

```ini
[net_aspire]
workload_drive = E:
```

Or pass `net_aspire:workload_drive=E:` to an existing HOBL invocation.
The selected drive must already be mounted and writable; HOBL does not format it.
The checkout and its build outputs use **`E:\aspire\dotnet11`**.
NuGet package, HTTP and plugin caches, .NET CLI home, and temporary files also use
isolated directories under `E:\hobl_workloads\net_aspire\dotnet11`.
The previous `E:\hobl_workloads\net_aspire\aspire` .NET 10 checkout and its caches
are not moved, deleted, or reused by this experiment.

Prep installs SDK 11.0.100 and keeps the original Aspire `v9.4.2` source tag,
project target frameworks, and build commands. Only the new checkout's
`global.json` SDK selection and `tools.dotnet` bootstrap version are changed:
`sdk.version = 11.0.100`, `rollForward = disable`, `allowPrerelease = false`.
Every prep/run/teardown checks the actual SDK from inside the checkout and fails
before build or clean if it is not exactly 11.0.100. This prevents a silent .NET 10
fallback; the run log records `Active SDK version: 11.0.100`.

The installed .NET SDK, HOBL scripts, logs, CSV and trace results remain in their
original locations. Clean, restore and build commands and timing are unchanged:
only `dotnet build --no-restore` is timed.

Prep state is keyed by SDK experiment, drive letter and volume identity, with a
success receipt inside the new checkout. The .NET 11 marker does not reuse an old
.NET 10 prep. Selecting a new or reformatted volume triggers prep without
invalidating the existing default-drive prep. Run and teardown use the same paths;
teardown preserves the checkout and caches. A missing, changed or unwritable volume
fails explicitly instead of falling back to another drive.
Selected-drive prep enables repository-local Git long-path support and keeps the
original clone-then-checkout flow and `v9.4.2` tag. If an earlier failed clone left
an incomplete checkout, rename that checkout to keep a backup before retrying prep;
prep never force-resets it.
Omit `workload_drive` to retain the original `<script drive>\aspire` checkout,
SDK selection policy, environment/cache defaults and `prep_version = "9"` marker.
Only the selected-drive experiment requires a new prep; no default-drive re-prep
is forced. For NTFS/ReFS comparisons, both measured runs must use the same SDK
experiment and matching hardware/build settings.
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
