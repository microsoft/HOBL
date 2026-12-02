use_petclinic_jdk() {
    local cpu arch hash name dest stage
    case "$(uname -m)" in
        arm64) cpu=aarch64; arch=aarch64; hash=30a242c5235b7c2a864c3a37ccc0418cc040232db283a175a8908f727678c25a ;;
        x86_64) cpu=x64; arch=x86_64; hash=76b22f67a81801b9ea3d2d3f4805a26dd49dd97ac213e838593d492a3fe6ec70 ;;
        *) log " ERROR - Unsupported macOS JDK architecture"; return 1 ;;
    esac
    if [ "$(sysctl -in sysctl.proc_translated 2>/dev/null)" = 1 ]; then
        log " ERROR - Run PetClinic natively, not under Rosetta"; return 1
    fi
    name="microsoft-jdk-25.0.5.1-1-macos-$cpu"
    dest="$BIN_DIR/mac_spring_petclinic_resources/$name"
    if [ "${1:-}" = install ] && [ ! -e "$dest" ]; then
        stage=$(mktemp -d "$dest.XXXXXX") || return 1
        curl -fsSL --retry 2 -o "$stage/jdk.tar.gz" "https://aka.ms/download-jdk/$name.tar.gz" &&
            printf '%s  %s\n' "$hash" "$stage/jdk.tar.gz" | shasum -a 256 -c - &&
            tar -xzf "$stage/jdk.tar.gz" -C "$stage" &&
            mv "$stage/jdk-25.0.5.1+2" "$dest" && rm "$stage/jdk.tar.gz" && rmdir "$stage" || return 1
    fi
    JAVA_HOME="$dest/Contents/Home"
    if ! { [ -x "$JAVA_HOME/bin/java" ] && [ -x "$JAVA_HOME/bin/javac" ] &&
        grep -Fxq 'JAVA_RUNTIME_VERSION="25.0.5.1+2-LTS"' "$JAVA_HOME/release" &&
        grep -Fxq 'IMPLEMENTOR="Microsoft"' "$JAVA_HOME/release" &&
        grep -Fxq "OS_ARCH=\"$arch\"" "$JAVA_HOME/release"; }; then
        log " ERROR - Expected Microsoft JDK 25.0.5.1+2-LTS ($arch) at $JAVA_HOME; re-prep required"
        return 1
    fi
    export JAVA_HOME PATH="$JAVA_HOME/bin:$PATH"
    log "Using Microsoft JDK 25.0.5.1+2-LTS ($arch): $JAVA_HOME"
}
