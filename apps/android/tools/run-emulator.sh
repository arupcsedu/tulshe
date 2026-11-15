#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export ANDROID_HOME="${ANDROID_HOME:-$PWD/.tools/android-sdk}"
export ANDROID_AVD_HOME="$PWD/.tools/avd"
export ANDROID_USER_HOME="$PWD/.tools/android-user"
if [[ -d "$PWD/.tools/jdk-17.0.21+9" ]]; then export JAVA_HOME="$PWD/.tools/jdk-17.0.21+9"; fi
mkdir -p "$ANDROID_AVD_HOME" "$ANDROID_USER_HOME"
if [[ ! -f "$ANDROID_AVD_HOME/TulsheApi35.ini" ]]; then
  printf 'no\n' | "$ANDROID_HOME/cmdline-tools/latest/bin/avdmanager" create avd --name TulsheApi35 --package 'system-images;android-35;google_apis;x86_64' --device pixel_5 --path "$ANDROID_AVD_HOME/TulsheApi35.avd"
fi
docker build --build-arg TULSHE_UID="$(id -u)" --build-arg TULSHE_GID="$(id -g)" -f tools/Emulator.Dockerfile -t tulshe-android-emulator:dev .
docker run --rm --name tulshe-android-cpu-dev --device=/dev/kvm --group-add="$(stat -c '%g' /dev/kvm)" --user="$(id -u):$(id -g)" --network=host -e ANDROID_HOME -e ANDROID_AVD_HOME -e ANDROID_USER_HOME -v "$PWD:$PWD" -v "$ANDROID_USER_HOME:/tmp/tulshe" tulshe-android-emulator:dev "$ANDROID_HOME/emulator/emulator" -avd TulsheApi35 -no-metrics -no-direct-adb -skip-adb-auth -no-window -no-audio -no-boot-anim -gpu swiftshader_indirect -memory 2048 -cores 2 -no-snapshot -port 5554
