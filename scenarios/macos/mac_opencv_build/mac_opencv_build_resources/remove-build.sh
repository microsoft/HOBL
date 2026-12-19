#!/bin/sh
# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

set -eu
group=$1 owner=$2
case "$group$owner" in *[!0-9a-f]*) echo "Invalid OpenCV tree identity" >&2; exit 1;; esac
[ "${#group}" = 16 ] && [ "${#owner}" = 32 ] || { echo "Invalid OpenCV tree identity" >&2; exit 1; }
bin=$(cd -P "$(dirname "$0")/.." && pwd -P)
root="$bin/opencv_build_work"
build="$root/b-$group"
marker="$build/.hobl-opencv-owner"
if [ -L "$root" ] || [ -L "$build" ] || [ -L "$marker" ] || [ ! -f "$marker" ] || [ "$(cat "$marker")" != "$owner" ]; then
    echo "Missing, redirected or unowned OpenCV build directory: $build" >&2
    exit 1
fi
rm -rf "$build"
