# Spring PetClinic Build & Test Workload

The Windows `spring_petclinic` and macOS `mac_spring_petclinic` scenarios build
and test [Spring PetClinic](https://github.com/spring-projects/spring-petclinic)
with the project's Maven Wrapper. Both use the same
[baseline](../../../utilities/open_source/petclinic/baseline.properties):

- PetClinic `1a87d2987d2cb7bd4247859db286b068cad1c40c` (Maven 3.10.2).
- Microsoft Build of OpenJDK `25+36-LTS`, using the native x64 or ARM64 archive
  for the operating system. Prep verifies the archive SHA-256 and extracts a
  private JDK in the scenario resources. System Java installations are not used.
- The full upstream test goal and JaCoCo configuration. The expected suite has
  79 passing tests and four skips (`findAll` and `ownerDetails` in both the
  MySQL and PostgreSQL integration tests). PetClinic skips these when Docker
  is unavailable. If they run, HOBL rejects the different workload rather
  than reporting a comparable time.

Prep checks out the exact revision and warms the Maven cache online. Each run
checks the checkout and JVM again before starting Maven. A stale or modified
checkout is not reset. Review local changes and re-run prep if validation fails.
The launchers ignore inherited JVM and Maven options and do not tune JIT or GC.

## Measurement and validation

Each loop runs an untimed `clean`, then times offline `-DskipTests package`
and offline `test`. `scenario_runtime` is the sum of the two wall times in
seconds. The default is five loops.

After prep's `clean verify` and after each timed test, the
[verifier](../../../utilities/open_source/petclinic/VerifyPetClinic.java) checks
Maven and the test JVM, requires JaCoCo execution data, and compares the SHA-256
of the sorted Surefire results with the baseline. A different test or skip fails
the run even if the counts match. Suite order is not forced. The latest
`*_test_cases.tsv` in `hobl_data` contains one `PASS` or `SKIP`, class name and
test name per row (tab-separated, UTF-8 with LF endings).

When updating the baseline, review the inventories on both platforms, update
the shared pins together, and bump both scenarios' `prep_version`. To run the
host and verifier tests on Windows, set `JAVA_HOME` to the pinned JDK and run
`python -m unittest discover -s scenarios\windows\spring_petclinic\tests` from
the HOBL repository root.

## Run the Maven workload standalone (Windows)

Set `JAVA_HOME` to the extracted Microsoft JDK above and use Git on `PATH`.
These commands reproduce the Maven goals, not HOBL's verification or timing.

```powershell
git clone https://github.com/spring-projects/spring-petclinic.git
Set-Location spring-petclinic
git checkout --detach 1a87d2987d2cb7bd4247859db286b068cad1c40c

# Populate the Maven cache once (online)
.\mvnw.cmd "-Dmaven.repo.local=..\m2-cache" -DskipTests dependency:go-offline
.\mvnw.cmd "-Dmaven.repo.local=..\m2-cache" clean verify

# Offline loop (only package and test are timed)
.\mvnw.cmd -V -o "-Dmaven.repo.local=..\m2-cache" clean
.\mvnw.cmd -o "-Dmaven.repo.local=..\m2-cache" -DskipTests package
.\mvnw.cmd -o "-Dmaven.repo.local=..\m2-cache" test
```
