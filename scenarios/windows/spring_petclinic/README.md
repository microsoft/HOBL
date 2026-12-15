# Spring PetClinic Build & Test Workload

Builds and tests the [Spring PetClinic](https://github.com/spring-projects/spring-petclinic)
Spring Boot sample app with Maven (`mvnw`). Windows and macOS share the
[PetClinic commit and JDK version](../../../utilities/open_source/petclinic.py).
It runs an offline `package` then `test` and reports build time and test time — a Java /
Maven developer inner-loop benchmark.

## What HOBL sets up (from `spring_petclinic_resources/spring_petclinic_prep.ps1`)

- winget: Git
- Microsoft Build of OpenJDK 25.0.5.1-1 (`25.0.5.1+2-LTS`) in the scenario resources
- Clones `spring-projects/spring-petclinic` @ commit
  `1a87d2987d2cb7bd4247859db286b068cad1c40c` to `<drive>\spring-petclinic`
- Pre-populates a local Maven cache so builds run fully offline

## Run it standalone (Windows)

Set `JAVA_HOME` to the Microsoft JDK above.

```powershell
winget install --id git.git --source winget

git clone https://github.com/spring-projects/spring-petclinic.git
cd spring-petclinic
git checkout --detach 1a87d2987d2cb7bd4247859db286b068cad1c40c

# Populate the Maven cache once (online)
.\mvnw.cmd "-Dmaven.repo.local=..\m2-cache" -DskipTests dependency:go-offline
.\mvnw.cmd "-Dmaven.repo.local=..\m2-cache" clean verify

# Timed workload (offline against the cache)
.\mvnw.cmd "-Dmaven.repo.local=..\m2-cache" clean
.\mvnw.cmd "-Dmaven.repo.local=..\m2-cache" -DskipTests package -o
.\mvnw.cmd "-Dmaven.repo.local=..\m2-cache" test -o
```

## Notes

- The `package`/`test` phases run offline (`-o`) against the pre-populated cache.
- Default: 5 loops (build + test each loop). Works on x64 and ARM64.
