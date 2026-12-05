#!/bin/bash
# Copies the Apple binaries the tools need from a macOS 10.14 system into ./apple (never committed).
# Usage: tools/prepare-apple.sh [root of a Mojave system, default /]
# Run it on the Mojave machine itself, or point it at a mounted Mojave volume.
set -euo pipefail
ROOT="${1:-/}"; HERE="$(cd "$(dirname "$0")/.." && pwd)"; A="$HERE/apple"; E="$ROOT/System/Library/Extensions"
V=$(/usr/libexec/PlistBuddy -c "Print :ProductVersion" "$ROOT/System/Library/CoreServices/SystemVersion.plist")
case "$V" in 10.14*) ;; *) echo "macOS $V found, 10.14.x needed"; exit 1;; esac
rm -rf "$A"; mkdir -p "$A/accel" "$A/work" "$A/kpi"
cp -R "$E/AppleIntelKBLGraphicsFramebuffer.kext" "$E/AppleIntelKBLGraphics.kext" "$A/"
cp "$E/AppleIntelKBLGraphicsMTLDriver.bundle/Contents/MacOS/AppleIntelKBLGraphicsMTLDriver" \
   "$E/AppleIntelKBLGraphicsGLDriver.bundle/Contents/MacOS/AppleIntelKBLGraphicsGLDriver" \
   "$E/AppleIntelGraphicsShared.bundle/Contents/MacOS/libMTLIGCCompilerPlugin.dylib" "$A/accel/"
for k in Mach Libkern IOKit BSDKernel Unsupported Private; do cp "$E/System.kext/PlugIns/$k.kext/$k" "$A/kpi/$k.bin"; done
cp "$E/IOPCIFamily.kext/IOPCIFamily" "$A/kpi/IOPCIFamily.bin"
cp "$ROOT/System/Library/Kernels/kernel" "$A/kernel.bin"
# x86_64 slices and disassembly for gen_native.py / live.py (needs lipo and otool: Xcode command line tools)
for d in MTL GL; do
  lipo -thin x86_64 "$A/accel/AppleIntelKBLGraphics${d}Driver" -output "$A/work/$d.bin"
  otool -tvj "$A/work/$d.bin" > "$A/work/$d.dis"
done
echo "macOS $V binaries ready in $A"
