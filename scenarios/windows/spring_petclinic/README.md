# Spring PetClinic Build & Test Workload

Builds and tests the [Spring PetClinic](https://github.com/spring-projects/spring-petclinic)
Spring Boot sample app with Maven (`mvnw`), pinned to commit `6feeae0f…` for reproducibility.
It runs an offline `package` then `test` and reports build time and test time — a Java /
Maven developer inner-loop benchmark.

## What HOBL sets up (from `spring_petclinic_resources/spring_petclinic_prep.ps1`)

- Microsoft Build of OpenJDK `25.0.5.0.2+1-LTS` from a SHA-256-pinned ARM64 archive; Git via winget
- Clones `spring-projects/spring-petclinic` @ commit
  `6feeae0f13e0e258eedc99832416b42bb13779b1` to `<drive>\spring-petclinic`
- Pre-populates a local Maven cache so builds run fully offline

## Select a workload volume on Windows

Windows and macOS prep and run use a scenario-private Microsoft OpenJDK
`25.0.5.0.2+1-LTS` (ARM64 only). Prep verifies the archive SHA-256;
run checks the vendor, full runtime build, source revision (`fff88c64340d`)
and architecture before invoking Maven.
Historical placement measurements below predate this patch alignment.

Without a parameter, HOBL uses the DUT's `E:` drive for the checkout,
`target`, staged JDK, Maven wrapper and dependency cache, user home and temp
under `E:\hobl-petclinic-volume`. To override it, set
`spring_petclinic:workspace_drive=D` (or `D:`). The selected drive must be
a ready local fixed volume; there is no fallback, creation, or formatting.
Prep is keyed by drive letter and volume GUID; reuse also requires a success
receipt on the workload volume. Replacing a volume at the same letter triggers
prep again. For a ReFS-only study set `spring_petclinic:workspace_filesystem=ReFS`
(`NTFS` is also supported); by default neither filesystem is required.
This tests the filesystem, not the Windows Dev Drive designation. HOBL logs and results remain
on the original HOBL drive. macOS does not take this parameter.

### Reference benchmark (1 December 2026)

Historical full-volume baseline, not a run of this change. Means in seconds
over five retained rounds per placement, without method probes. `clean` is
excluded; `package -DskipTests` and the separate `test` command run offline.

| Placement | Package | Test | Total |
|---|---:|---:|---:|
| Windows ReFS | 6.958 | 15.770 | 22.728 |
| macOS APFS | 2.862 | 7.115 | 9.977 |
| Windows NTFS (reference) | 7.702 | 16.724 | 24.426 |
| Windows ReFS minus macOS APFS | 4.096 | 8.655 | 12.751 |

These are platform/placement comparisons, not an isolated filesystem speedup.
[Per-round CSV](https://github.com/vanzue/java-windows-performance/blob/499bad13d950c9016c3bbb8a9e32560f1107e3b4/results/2026-12-01-petclinic-full-volume/baseline.csv)
and [methodology](https://github.com/vanzue/java-windows-performance/blob/499bad13d950c9016c3bbb8a9e32560f1107e3b4/docs/investigations/2026-12-01-petclinic-full-volume.md).

## Run it standalone (Windows)

```powershell
# Set JAVA_HOME to ARM64 Microsoft OpenJDK 25.0.5.0.2+1-LTS before starting.
winget install --id git.git --source winget

git clone https://github.com/spring-projects/spring-petclinic.git
cd spring-petclinic
git checkout 6feeae0f13e0e258eedc99832416b42bb13779b1

# Populate the Maven cache once (online)
.\mvnw.cmd -Dmaven.repo.local=..\m2-cache dependency:go-offline
.\mvnw.cmd -Dmaven.repo.local=..\m2-cache verify

# Timed workload (offline against the cache)
.\mvnw.cmd clean
.\mvnw.cmd -Dmaven.repo.local=..\m2-cache -DskipTests package -o
.\mvnw.cmd -Dmaven.repo.local=..\m2-cache test -o
```

## Notes

- The `package`/`test` phases run offline (`-o`) against the pre-populated cache.
- Default: 5 loops (build + test each loop).
