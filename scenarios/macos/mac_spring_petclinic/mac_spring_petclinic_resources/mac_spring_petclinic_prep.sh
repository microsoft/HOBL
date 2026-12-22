#!/bin/sh
# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

# Set BIN_DIR to /Users/Shared/hobl_bin
BIN_DIR="/Users/Shared/hobl_bin"
RESOURCES=$(cd "$(dirname "$0")" && pwd) || {
    echo " ERROR - Cannot locate resources for $0" >&2
    exit 1
}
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

cd $BIN_DIR || {
    log " ERROR - Failed to change to $BIN_DIR"
    exit 1
}

# Keep the PetClinic and JDK pins in sync with mac_spring_petclinic_run.sh, both Windows scripts and the Windows README.md.
# When changing pins, bump prep_version on affected platforms.
# Clone repo (or verify it exists)
COMMIT="1a87d2987d2cb7bd4247859db286b068cad1c40c"
log "-- Checking out Spring PetClinic $COMMIT"
if [ -d "$BIN_DIR/spring-petclinic/.git" ]; then
    changes=$(git -C "$BIN_DIR/spring-petclinic" status --porcelain --untracked-files=all) || {
        log " ERROR - Cannot check Spring PetClinic working tree at $BIN_DIR/spring-petclinic."
        exit 1
    }
    if [ -n "$changes" ]; then
        log " ERROR - Spring PetClinic checkout contains local changes at $BIN_DIR/spring-petclinic. Resolve them before re-running prep:"
        log "$changes"
        exit 1
    fi
    log "-- Spring PetClinic working tree is clean"
    git -C "$BIN_DIR/spring-petclinic" fetch origin "$COMMIT"
    check_status "Git fetch"
else
    git clone https://github.com/spring-projects/spring-petclinic.git
    check_status "Git clone"
fi
cd "$BIN_DIR/spring-petclinic" || {
    log " ERROR - Failed to change to $BIN_DIR/spring-petclinic"
    exit 1
}
git checkout --detach "$COMMIT"
check_status "Checking out Spring PetClinic"
rev=$(git rev-parse HEAD) && [ "$rev" = "$COMMIT" ] || {
    log " ERROR - PetClinic revision is '$rev', expected $COMMIT."
    exit 1
}
log "PetClinic revision: $rev"

log "-- Installing Microsoft OpenJDK 25"
# Update both architecture-specific SHA-256 hashes whenever the JDK archive version changes.
case "$(uname -m)" in
    arm64)
        arch=aarch64
        jdk_sha256=30a242c5235b7c2a864c3a37ccc0418cc040232db283a175a8908f727678c25a
        ;;
    x86_64)
        arch=x64
        jdk_sha256=76b22f67a81801b9ea3d2d3f4805a26dd49dd97ac213e838593d492a3fe6ec70
        ;;
    *) log " ERROR - Unsupported architecture: $(uname -m)"; exit 1 ;;
esac
url="https://aka.ms/download-jdk/microsoft-jdk-25.0.5.1-1-macos-$arch.tar.gz"
(
    archive=$(mktemp "$RESOURCES/jdk.tar.gz.XXXXXX") || {
        log " ERROR - Failed to create temporary JDK archive in $RESOURCES"
        exit 1
    }
    trap 'rm -f "$archive"' EXIT
    log "-- Downloading $url"
    curl -fsSL -o "$archive" "$url" || { log " ERROR - JDK download failed: $url"; exit 1; }
    actual=$(shasum -a 256 < "$archive") || { log " ERROR - Cannot hash $archive"; exit 1; }
    actual=${actual%% *}
    if [ "$actual" != "$jdk_sha256" ]; then
        log " ERROR - JDK SHA-256 mismatch for $url: expected $jdk_sha256, got $actual"
        exit 1
    fi
    # The macOS archive starts with ./jdk-<version>/Contents/Home.
    rm -rf "$RESOURCES/jdk" || { log " ERROR - Failed to remove JDK directory: $RESOURCES/jdk"; exit 1; }
    mkdir -p "$RESOURCES/jdk" || { log " ERROR - Failed to create JDK directory: $RESOURCES/jdk"; exit 1; }
    tar -xzf "$archive" -C "$RESOURCES/jdk" --strip-components 2 || {
        log " ERROR - Failed to extract JDK archive $archive to $RESOURCES/jdk"
        exit 1
    }
)
check_status "Installing Microsoft OpenJDK"

# Verify Java is available
log "-- Verifying Java installation"
JAVA_HOME="$RESOURCES/jdk/Contents/Home"
if [ -x "$JAVA_HOME/bin/java" ]; then
    export JAVA_HOME
    export PATH="$JAVA_HOME/bin:$PATH"
    log "✓ Java found at $JAVA_HOME"
else
    log " ERROR - Java not found at expected location"
    exit 1
fi

check_command "java" || exit 1

# Verify Java version
java_output=$("$JAVA_HOME/bin/java" -version 2>&1) || {
    log " ERROR - Failed to run $JAVA_HOME/bin/java -version: $java_output"
    exit 1
}
log "$java_output"
JAVA_VERSION=$(printf '%s\n' "$java_output" | awk -F '"' '/^openjdk version / {print $2; exit}')
if [ "$JAVA_VERSION" != "25.0.5.1" ]; then
    log " ERROR - Java version is $JAVA_VERSION, expected 25.0.5.1"
    exit 1
fi

log "-- Create local Maven directory"
if [ ! -d "$BIN_DIR/m2-spring-petclinic" ]; then
    mkdir $BIN_DIR/m2-spring-petclinic
    check_status "Creating Maven directory"
else
    log "✓ Maven directory already exists"
fi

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
./mvnw -Dmaven.repo.local=$BIN_DIR/m2-spring-petclinic -DskipTests dependency:go-offline
check_status "Maven dependency go-offline"

log "-- Clean and verify build online"
./mvnw -Dmaven.repo.local=$BIN_DIR/m2-spring-petclinic clean verify
check_status "Maven clean verify"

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