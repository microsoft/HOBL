#!/bin/zsh
# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

set -e
version=$1
commit=$2
group=$3
phase=$4
iteration=$5
volume=${6:-default}
if ! [[ "$version" =~ ^([45]\.x|[0-9]+\.[0-9]+\.[0-9]+(-[A-Za-z0-9]+)?|[0-9a-f]{40})$ &&
        "$commit" =~ ^[0-9a-f]{40}$ && "$group" =~ ^[0-9a-f]{16}$ &&
        "$phase" =~ ^(warmup|measured)$ && "$iteration" =~ ^[1-9][0-9]*$ && "$volume" =~ ^(default|APFS)$ ]]; then
    echo "Invalid OpenCV run selection" >&2
    exit 1
fi
bin="$(cd "$(dirname "$0")/.." && pwd)"
raw="$(dirname "$bin")/hobl_data/opencv_raw/$group"
prefix="${phase}_$iteration"
build="$bin/opencv_build_work/b-$group"
source ~/.zprofile
export PYENV_VERSION=3.12.10
export LC_ALL=C
if grep -qx 'recipe=legacy' "$raw/configuration.txt"; then
    ffmpeg_prefix="$(/opt/homebrew/bin/brew --prefix ffmpeg@6)"
    export PKG_CONFIG_PATH="$ffmpeg_prefix/lib/pkgconfig:${PKG_CONFIG_PATH:-}"
fi
actual=$(git -C "$bin/opencv_build_work/$version/src" rev-parse --verify HEAD)
if [[ "$actual" != "$commit" || "$(cat "$build/.hobl-opencv-commit")" != "$commit" ]]; then
    echo "OpenCV $version is not prepared at $commit" >&2
    exit 1
fi
jobs=$(sed -n 's/^parallel_jobs=//p' "$raw/configuration.txt")
[[ "$jobs" =~ ^[1-9][0-9]*$ ]] || { echo "Invalid prepared parallelism: $jobs" >&2; exit 1; }
cd "$build"
seconds=null
fail_loop() {
    printf 'HOBL_OPENCV_LOOP={"status":"failed","reason":"%s failed; see %s_%s.log","seconds":%s}\n' "$1" "$prefix" "$1" "$seconds"
    exit 1
}
if [[ "$volume" == APFS ]]; then
    verify_apfs() {
        local dir device first="" plist fs
        for dir in "$bin/opencv_build_work/$version/src" "$build"; do
            device=$(df -P "$dir" | awk 'END {print $1}') || return 1
            [[ "$device" == /dev/* ]] || { echo "Expected a local volume for $dir: $device"; return 1; }
            plist="$raw/${prefix}_${dir:t}_volume.plist"
            /usr/sbin/diskutil info -plist "$device" > "$plist" || return 1
            fs=$(/usr/bin/plutil -extract FilesystemType raw -o - "$plist") || return 1
            echo "$dir: $device ($fs)"
            [[ "$fs" == apfs && ( -z "$first" || "$device" == "$first" ) ]] || return 1
            first=$device
        done
    }
    verify_apfs > "$raw/${prefix}_workspace.log" 2>&1 || fail_loop workspace
fi
cmake --build . --target clean --config Release > "$raw/${prefix}_clean.log" 2>&1 || fail_loop clean
/usr/bin/time -p -o "$raw/${prefix}_time.log" \
    cmake --build . --config Release --parallel "$jobs" > "$raw/${prefix}_build.log" 2>&1 || fail_loop build
# POSIX time reports wall, user and system seconds; keep the two CPU fields for
# consumers of the original macOS one-loop result.
read -r seconds user_s sys_s cpu_s <<< "$(awk '
    $1 == "real" { r=$2 } $1 == "user" { u=$2 } $1 == "sys" { s=$2 }
    END { if (r != "" && u != "" && s != "") print r, u, s, u+s }
' "$raw/${prefix}_time.log")"
for value in "$seconds" "$user_s" "$sys_s" "$cpu_s"; do
    [[ "$value" =~ ^[0-9]+([.][0-9]+)?$ ]] || { echo "Invalid time output for $prefix" >&2; exit 1; }
done
./bin/opencv_version > "$raw/${prefix}_check.log" 2>&1 || fail_loop check
printf 'HOBL_OPENCV_LOOP={"status":"passed","seconds":%s,"build_user":%s,"build_sys":%s,"build_cputime":%s}\n' \
    "$seconds" "$user_s" "$sys_s" "$cpu_s"
