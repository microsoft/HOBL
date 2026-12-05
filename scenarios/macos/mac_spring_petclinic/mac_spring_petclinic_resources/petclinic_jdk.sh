use_petclinic_jdk() {
    local hash name dest stage
    if [ "$(uname -m)" != arm64 ]; then
        log " ERROR - PetClinic requires native ARM64 macOS"; return 1
    fi
    hash=c9cf199844411c8bafd05722d2547538300523a63ff6207a440c71b175ff7873
    name=microsoft-jdk-25.0.5.0.2-macos-aarch64
    dest="$BIN_DIR/mac_spring_petclinic_resources/$name"
    if [ "${1:-}" = install ] && [ ! -e "$dest" ]; then
        stage=$(mktemp -d "$dest.XXXXXX") || return 1
        curl -fsSL --retry 2 -o "$stage/jdk.tar.gz" "https://aka.ms/download-jdk/$name.tar.gz" &&
            printf '%s  %s\n' "$hash" "$stage/jdk.tar.gz" | shasum -a 256 -c - &&
            tar -xzf "$stage/jdk.tar.gz" -C "$stage" &&
            mv "$stage/jdk-25.0.5.0.2+1" "$dest" && rm "$stage/jdk.tar.gz" && rmdir "$stage" || return 1
    fi
    JAVA_HOME="$dest/Contents/Home"
    if ! { [ -x "$JAVA_HOME/bin/java" ] && [ -x "$JAVA_HOME/bin/javac" ] &&
        grep -Fxq 'JAVA_RUNTIME_VERSION="25.0.5.0.2+1-LTS"' "$JAVA_HOME/release" &&
        grep -Fxq 'IMPLEMENTOR="Microsoft"' "$JAVA_HOME/release" &&
        grep -Fxq 'SOURCE=".:git:fff88c64340d"' "$JAVA_HOME/release" &&
        grep -Fxq 'OS_ARCH="aarch64"' "$JAVA_HOME/release"; }; then
        log " ERROR - Expected Microsoft JDK 25.0.5.0.2+1-LTS (ARM64) at $JAVA_HOME; re-prep required"
        return 1
    fi
    export JAVA_HOME PATH="$JAVA_HOME/bin:$PATH"
    log "Using Microsoft JDK 25.0.5.0.2+1-LTS (ARM64): $JAVA_HOME"
}
