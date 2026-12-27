#!/bin/sh
set -eu

cd "$(dirname "$0")/arm64-v8a"

# The emulator looks for system/build.prop in an AOSP build directory.
mkdir -p system
ln -sf ../build.prop system/build.prop

export ANDROID_BUILD_TOP="$PWD" ANDROID_PRODUCT_OUT="$PWD"
exec "$ANDROID_HOME/emulator/emulator" \
    -skin 1920x1080 -cores 4 -memory 4096 -accel on -gpu host -no-snapshot "$@"
