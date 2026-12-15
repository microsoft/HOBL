#!/bin/sh
# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

petclinic_pin() {
    # The Windows host may have checked out the shared properties file with CRLF.
    awk -F= -v key="$1" '$1 == key { sub(/\r$/, "", $2); print $2; exit }' "$RESOURCES/petclinic/baseline.properties"
}

enter_petclinic() {
    local arch runtime url archive hash repo origin commit head changes
    case "$(uname -m)" in
        arm64) arch=aarch64 ;;
        x86_64)
            # A translated shell on Apple Silicon reports x86_64.
            if [ "$(sysctl -in sysctl.proc_translated 2>/dev/null)" = 1 ]; then
                arch=aarch64
            else
                arch=x64
            fi ;;
        *) log " ERROR - Unsupported PetClinic architecture: $(uname -m)"; exit 1 ;;
    esac
    runtime=$(petclinic_pin jdk_runtime)
    export JAVA_HOME="$RESOURCES/jdk-${runtime%-LTS}/Contents/Home"
    if [ "${1:-}" = prep ] && [ ! -d "$JAVA_HOME" ]; then
        url="https://aka.ms/download-jdk/microsoft-jdk-$(petclinic_pin jdk_version)-macos-$arch.tar.gz"
        log "Downloading Microsoft OpenJDK from $url"
        archive=$(mktemp "$RESOURCES/.jdk.XXXXXX") || exit 1
        hash=$(petclinic_pin "macos_${arch}_archive")
        if ! curl -fsSL --retry 2 -o "$archive" "$url" ||
            ! printf '%s  %s\n' "$hash" "$archive" | shasum -a 256 -c - ||
            ! tar -xzf "$archive" -C "$RESOURCES"; then
            rm -f "$archive"
            log " ERROR - Failed to download, verify or extract Microsoft OpenJDK from $url"
            exit 1
        fi
        rm -f "$archive"
    fi

    hash=$(petclinic_pin "macos_${arch}_jvm")
    if [ ! -x "$JAVA_HOME/bin/java" ] || [ ! -x "$JAVA_HOME/bin/javac" ] ||
        ! printf '%s  %s\n' "$hash" "$JAVA_HOME/lib/server/libjvm.dylib" | shasum -a 256 -c -; then
        log " ERROR - Expected Microsoft OpenJDK $runtime ($arch) at $JAVA_HOME. Re-run prep."
        exit 1
    fi
    unset JAVA_TOOL_OPTIONS JDK_JAVA_OPTIONS _JAVA_OPTIONS JDK_JAVAC_OPTIONS \
        MAVEN_OPTS MAVEN_ARGS MAVEN_DEBUG_OPTS JVM_CONFIG_MAVEN_OPTS MAVEN_BASEDIR \
        MAVEN_PROJECTBASEDIR MAVEN_CONFIG MVNW_REPOURL MVNW_VERBOSE MVNW_USERNAME MVNW_PASSWORD
    export PATH="$JAVA_HOME/bin:$PATH" MAVEN_SKIP_RC=1
    export MAVEN_USER_HOME="$BIN_DIR/m2-spring-petclinic"
    log "Using Microsoft OpenJDK $runtime ($arch) at $JAVA_HOME"

    repo="$BIN_DIR/spring-petclinic"
    origin=https://github.com/spring-projects/spring-petclinic.git
    commit=$(petclinic_pin commit)
    if [ "${1:-}" = prep ] && [ ! -e "$repo" ]; then
        git clone "$origin" "$repo"
        check_status "Git clone"
    fi
    if [ ! -e "$repo/.git" ] || [ "$(git -C "$repo" config --get remote.origin.url)" != "$origin" ]; then
        log " ERROR - Expected a Spring PetClinic checkout at $repo. Check the directory and re-run prep."
        exit 1
    fi
    cd "$repo" || exit 1
    changes=$(git status --porcelain --untracked-files=all) || exit 1
    if [ -n "$changes" ]; then
        log " ERROR - Expected a clean Spring PetClinic checkout at $repo. Review local changes before re-running prep."
        exit 1
    fi
    if [ "${1:-}" = prep ]; then
        git fetch origin "$commit"
        check_status "Fetching pinned Spring PetClinic revision"
        git checkout --detach --no-overwrite-ignore "$commit"
        check_status "Checking out pinned Spring PetClinic revision"
    fi
    head=$(git rev-parse HEAD) || exit 1
    if [ "$head" != "$commit" ]; then
        log " ERROR - Expected Spring PetClinic $commit at $repo, found $head. Re-run prep."
        exit 1
    fi
    log "Using Spring PetClinic $head at $repo"
    if [ "${1:-}" = prep ]; then
        "$JAVA_HOME/bin/javac" -d "$RESOURCES/petclinic" "$RESOURCES/petclinic/VerifyPetClinic.java"
        check_status "Compiling PetClinic verifier"
    fi
}
