#!/bin/sh
# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

# Set BIN_DIR to /Users/Shared/hobl_bin
BIN_DIR="/Users/Shared/hobl_bin"
RESOURCES=$(cd "$(dirname "$0")" && pwd) || exit 1
LOG_DIR="/Users/Shared/hobl_data"
LOG_FILE="$LOG_DIR/mac_spring_petclinic_prep.log"
mkdir -p "$LOG_DIR"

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

# Helper function to verify command exists
check_command() {
    if command -v "$1" >/dev/null 2>&1; then
        log "✓ $1 is available"
        return 0
    else
        log " ERROR - $1 is not available"
        return 1
    fi
}

echo "-- mac_spring_petclinic_prep.sh started $(date)" > "$LOG_FILE"
log "-- Spring Petclinic prep started"

# Check if BIN_DIR exists
if [ ! -d "$BIN_DIR" ]; then
    log " ERROR - $BIN_DIR does not exist"
    exit 1
fi
log "✓ BIN_DIR exists: $BIN_DIR"

# Installing XCode tools
log "-- Installing XCode tools"
if xcode-select -p >/dev/null 2>&1; then
    log "✓ XCode tools already installed"
else
    xcode-select --install 2>/dev/null || true
    
    # Wait for installation to complete (up to 10 minutes)
    log "Waiting for XCode tools installation to complete..."
    MAX_WAIT=600  # 10 minutes
    ELAPSED=0
    while [ $ELAPSED -lt $MAX_WAIT ]; do
        if xcode-select -p >/dev/null 2>&1; then
            log "✓ XCode tools installation completed"
            break
        fi
        sleep 10
        ELAPSED=$((ELAPSED + 10))
        log "  Still waiting... ($ELAPSED seconds elapsed)"
    done
    
    # Final verification
    if ! xcode-select -p >/dev/null 2>&1; then
        log " ERROR - XCode tools installation did not complete within $MAX_WAIT seconds"
        log "Please install XCode tools manually and re-run this script"
        exit 1
    fi
fi

. "$RESOURCES/mac_spring_petclinic_env.sh" || exit 1
enter_petclinic prep || exit 1

log "-- Create local Maven directory"
mkdir -p "$MAVEN_USER_HOME"
check_status "Creating Maven directory"

# Verify mvnw wrapper exists
if [ ! -f "./mvnw" ]; then
    log " ERROR - Maven wrapper (mvnw) not found in repository"
    exit 1
fi
log "✓ Maven wrapper found"

# Make mvnw executable
chmod +x ./mvnw
check_status "Making mvnw executable"

log "-- Warm Maven cache online"
./mvnw "-Dmaven.repo.local=$MAVEN_USER_HOME" -DskipTests dependency:go-offline
check_status "Maven dependency go-offline"

log "-- Clean and verify build online"
VERIFY_LOG="$LOG_DIR/mac_spring_petclinic_maven_verify.log"
./mvnw -V "-Dmaven.repo.local=$MAVEN_USER_HOME" clean verify > "$VERIFY_LOG" 2>&1
check_status "Maven clean verify (see $VERIFY_LOG)"
"$JAVA_HOME/bin/java" -cp "$RESOURCES/petclinic" VerifyPetClinic "$VERIFY_LOG" "$LOG_DIR/mac_spring_petclinic_test_cases.tsv"
check_status "Verifying PetClinic baseline"

# Final verification
log ""
log "-- Running final verification checks --"
check_command "git" || exit 1
check_command "java" || exit 1

# Verify target directory was created
if [ -d "./target" ]; then
    log "✓ Build target directory exists"
else
    log " ERROR - Build target directory not found"
    exit 1
fi

# Verify JAR file was created
JAR_FILE=$(find ./target -name "spring-petclinic-*.jar" -type f 2>/dev/null | head -n 1)
if [ -n "$JAR_FILE" ]; then
    log "✓ Spring Petclinic JAR found: $(basename $JAR_FILE)"
else
    log " ERROR - Spring Petclinic JAR not found in target directory"
    exit 1
fi

log ""
log "✓ All checks passed - Machine is ready to run Spring Petclinic"
log "-- Spring Petclinic prep completed successfully"
exit 0