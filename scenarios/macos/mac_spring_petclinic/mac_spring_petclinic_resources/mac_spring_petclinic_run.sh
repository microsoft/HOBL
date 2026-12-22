#!/bin/sh
# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

LOG_DIR="/Users/Shared/hobl_data"
METRICS_FILE="$LOG_DIR/mac_spring_petclinic_results.csv"
LOG_FILE="$LOG_DIR/mac_spring_petclinic_run.log"

# Create log directory if it doesn't exist
if [ ! -d "$LOG_DIR" ]; then
    mkdir -p "$LOG_DIR"
fi

log() {
    echo "$1"
    echo "$1" >> "$LOG_FILE"
}

# Helper function for error checking
check_status() {
    if [ $? -ne 0 ]; then
        log " ERROR - $1 failed"
        exit 1
    fi
    log "✓ $1 successful"
}

fail_prep_check() {
    log " ERROR - $1"
    log " ERROR - Re-prep required: delete $BIN_DIR/prep_status/mac_spring_petclinic10 and re-run."
    exit 1
}

# Helper function to parse time output and calculate cputime
# Args: $1 = time log file, $2 = phase name prefix (e.g., "build" or "test")
# Sets: <prefix>_real, <prefix>_user, <prefix>_sys, <prefix>_cputime
#
# Time metrics explained:
#   Real - Wall clock time from start to finish of the call. This is all elapsed time
#          including time slices used by other processes and time the process spends
#          blocked (for example if it is waiting for I/O to complete).
#
#   User - The amount of CPU time spent in user-mode code (outside the kernel) within
#          the process. This is only actual CPU time used in executing the process.
#          Other processes and time the process spends blocked do not count towards
#          this figure.
#
#   Sys  - The amount of CPU time spent in the kernel within the process. This means
#          executing CPU time spent in system calls within the kernel, as opposed to
#          library code, which is still running in user-space. Like 'user', this is
#          only CPU time used by the process.
#
#   User+Sys (cputime) - How much actual CPU time your process used. Note that this is
#          across all CPUs, so if the process has multiple threads on a multi-processor
#          system, it could potentially exceed the wall clock time reported by 'Real'.
#          These figures include the 'User' and 'Sys' time of all child processes when
#          they could have been collected (e.g., by wait(2) or waitpid(2)).
#
parse_time_output() {
    local time_file="$1"
    local prefix="$2"
    
    if [ ! -f "$time_file" ]; then
        log " ERROR - Time log file not found: $time_file"
        return 1
    fi
    
    # Parse the -p format output (real, user, sys on separate lines)
    local real_val=$(grep "^real" "$time_file" | awk '{print $2}')
    local user_val=$(grep "^user" "$time_file" | awk '{print $2}')
    local sys_val=$(grep "^sys" "$time_file" | awk '{print $2}')
    
    # Calculate cputime = user + sys
    local cputime=$(echo "$user_val + $sys_val" | bc)
    
    # Export values using eval for dynamic variable names
    eval "${prefix}_real=$real_val"
    eval "${prefix}_user=$user_val"
    eval "${prefix}_sys=$sys_val"
    eval "${prefix}_cputime=$cputime"
    
    log "✓ Parsed $prefix phase: real=${real_val}s, user=${user_val}s, sys=${sys_val}s, cputime=${cputime}s"
}

echo "-- mac_spring_petclinic_run.sh started $(date)" > "$LOG_FILE"
log "-- spring_petclinic run started"

# Source profile
if [ -f ~/.zprofile ]; then
    source ~/.zprofile
    check_status "Loading profile"
fi

BIN_DIR="/Users/Shared/hobl_bin"
# Keep the commit and Java runtime check in sync with mac_spring_petclinic_prep.sh and the Windows pins.
EXPECTED_COMMIT="1a87d2987d2cb7bd4247859db286b068cad1c40c"
RESOURCES=$(cd "$(dirname "$0")" && pwd) || fail_prep_check "Cannot locate resources for $0"
export JAVA_HOME="$RESOURCES/jdk/Contents/Home"
export PATH="$JAVA_HOME/bin:$PATH"

log "-- Verifying pinned workload"
log "JAVA_HOME: $JAVA_HOME"
[ -x "$JAVA_HOME/bin/java" ] || fail_prep_check "Pinned JDK missing at $JAVA_HOME/bin/java"
java_output=$("$JAVA_HOME/bin/java" -version 2>&1) ||
    fail_prep_check "Failed to run $JAVA_HOME/bin/java -version: $java_output"
log "$java_output"
JAVA_VERSION=$(printf '%s\n' "$java_output" | awk -F '"' '/^openjdk version / {print $2; exit}')
[ "$JAVA_VERSION" = "25.0.5.1" ] || fail_prep_check "Java version is '$JAVA_VERSION', expected 25.0.5.1"

cd "$BIN_DIR/spring-petclinic" || fail_prep_check "Failed to change to $BIN_DIR/spring-petclinic"
log "✓ Current directory: $(pwd)"
rev=$(git rev-parse HEAD 2>&1) || fail_prep_check "Cannot read PetClinic revision: $rev"
[ "$rev" = "$EXPECTED_COMMIT" ] || fail_prep_check "PetClinic revision is '$rev', expected $EXPECTED_COMMIT"
log "PetClinic revision: $rev"

# Verify Maven wrapper exists
[ -f "./mvnw" ] || fail_prep_check "Maven wrapper (mvnw) not found"
log "✓ Maven wrapper found"

log "-- Cleaning previous build"
# Redirect Maven output to a per-phase log under hobl_data so it is preserved
# in the results share. Without redirection, stdout goes only to the RPC
# buffer and is lost on RPC timeout.
MAVEN_CLEAN_LOG="$LOG_DIR/mac_spring_petclinic_maven_clean.log"
log "-- Maven clean output: $MAVEN_CLEAN_LOG"
./mvnw -Dmaven.repo.local=$BIN_DIR/m2-spring-petclinic clean > "$MAVEN_CLEAN_LOG" 2>&1
check_status "Maven clean"

log "-- spring_petclinic build started"

MAVEN_BUILD_LOG="$LOG_DIR/mac_spring_petclinic_maven_build.log"
log "-- Maven build output: $MAVEN_BUILD_LOG"
/usr/bin/time -p -o "$LOG_DIR/mac_spring_petclinic_build_time.log" ./mvnw -o -Dmaven.repo.local=$BIN_DIR/m2-spring-petclinic -DskipTests package > "$MAVEN_BUILD_LOG" 2>&1
check_status "Maven package (build)"

# Parse build phase timing
parse_time_output "$LOG_DIR/mac_spring_petclinic_build_time.log" "build"

log "-- spring_petclinic build ended"

log "-- spring_petclinic tests started"

MAVEN_TEST_LOG="$LOG_DIR/mac_spring_petclinic_maven_test.log"
log "-- Maven test output: $MAVEN_TEST_LOG"
/usr/bin/time -p -o "$LOG_DIR/mac_spring_petclinic_test_time.log" ./mvnw -o -Dmaven.repo.local=$BIN_DIR/m2-spring-petclinic test > "$MAVEN_TEST_LOG" 2>&1
check_status "Maven test"

# Parse test phase timing
parse_time_output "$LOG_DIR/mac_spring_petclinic_test_time.log" "test"

log "-- spring_petclinic tests completed"

# Strip Maven colors and exclude per-suite lines, which end with timing and suite names.
expected_summary="Tests run: 83, Failures: 0, Errors: 0, Skipped: 4"
summary=$(awk '
    { gsub(/\033\[[0-9;]*m/, ""); sub(/[[:space:]]+$/, "") }
    match($0, /Tests run: [0-9]+, Failures: [0-9]+, Errors: [0-9]+, Skipped: [0-9]+$/) {
        total = substr($0, RSTART)
    }
    END { print total }
' "$MAVEN_TEST_LOG")
if [ -n "$summary" ]; then
    log "Surefire summary: $summary"
    if [ "$summary" != "$expected_summary" ]; then
        log " WARNING - Unexpected PetClinic test summary. Expected $expected_summary. Check Docker availability."
    fi
else
    log " WARNING - No Surefire summary found in $MAVEN_TEST_LOG"
fi

# ============================================================================
# Calculate scenario_runtime and save metrics
# ============================================================================
# Use real (wall clock) time for scenario_runtime as it represents actual elapsed time
scenario_runtime=$(echo "$build_real + $test_real" | bc)

log ""
log "========================================"
log "Spring Pet Clinic Metrics Summary"
log "========================================"
log "Build Phase: real=${build_real}s, user=${build_user}s, sys=${build_sys}s, cputime=${build_cputime}s"
log "Test Phase:  real=${test_real}s, user=${test_user}s, sys=${test_sys}s, cputime=${test_cputime}s"
log "scenario_runtime (total real time): ${scenario_runtime}s"
log "========================================"

# Write metrics CSV file (key,value format)
cat > "$METRICS_FILE" << EOF
scenario_runtime,$scenario_runtime
build_real,$build_real
build_user,$build_user
build_sys,$build_sys
build_cputime,$build_cputime
test_real,$test_real
test_user,$test_user
test_sys,$test_sys
test_cputime,$test_cputime
EOF

log "✓ Metrics saved to: $METRICS_FILE"

exit 0