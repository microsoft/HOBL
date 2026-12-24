#!/bin/sh
# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

set -e

OUTDIR="Output"
NATIVE_DIR="obj/native"
DYLIB="libHoblScreenCapture.dylib"

# build the ScreenCaptureKit capture library (requires the Xcode Command Line Tools)
mkdir -p $NATIVE_DIR
clang -dynamiclib -O2 -Wall -arch arm64 -mmacosx-version-min=12.3 -fobjc-arc -fvisibility=hidden \
    -install_name @rpath/$DYLIB \
    -weak_framework ScreenCaptureKit -framework Foundation -framework CoreMedia -framework CoreVideo -framework CoreGraphics \
    -o $NATIVE_DIR/$DYLIB macos/HoblScreenCapture.m macos/hsc_region.c
# Apple Silicon only runs signed code, so ad-hoc sign it
codesign --force --sign - $NATIVE_DIR/$DYLIB

# build InputInjector for macOS
dotnet publish -f net8.0-macos -r osx-arm64 -c Release -o $OUTDIR /p:OS=MACOS
# Extract package to ease install
rm -rf $OUTDIR/out
pkgutil --expand-full $OUTDIR/InputInject-1.0.pkg $OUTDIR/out
cp -r $OUTDIR/out/InputInject.pkg/Payload/InputInject.app/Contents/MonoBundle $OUTDIR/osx-arm64
rm -rf $OUTDIR/out
# The capture library must sit next to InputInject.dll
cp $NATIVE_DIR/$DYLIB $OUTDIR/osx-arm64/
# Zip it
zip -j $OUTDIR/InputInject_osx-arm64.zip $OUTDIR/osx-arm64/*
rm -rf $OUTDIR/osx-arm64