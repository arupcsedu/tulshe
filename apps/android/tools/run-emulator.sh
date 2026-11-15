#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export ANDROID_HOME="${ANDROID_HOME:-$PWD/.tools/android-sdk}"
export ANDROID_AVD_HOME="$PWD/.tools/avd"
export ANDROID_USER_HOME="$PWD/.tools/android-user"
if [[ -d "$PWD/.tools/jdk-17.0.21+9" ]]; then export JAVA_HOME="$PWD/.tools/jdk-17.0.21+9"; fi
push_emulator_port="${TULSHE_EMULATOR_PORT:-5564}"
push_adb_key="${TULSHE_ADB_KEY_FILE:-$HOME/.android/adbkey}"
if [[ ! -r "$push_adb_key" ]]; then echo 'Set TULSHE_ADB_KEY_FILE to the existing host ADB private-key path; its contents are never copied or printed.' >&2; exit 1; fi
if docker inspect tulshe-android-cpu-dev >/dev/null 2>&1 && "$ANDROID_HOME/platform-tools/adb" -s "emulator-$push_emulator_port" get-state 2>/dev/null | rg -q '^device$'; then echo "Tulshe API35 emulator-$push_emulator_port is already online."; exit 0; fi
mkdir -p "$ANDROID_AVD_HOME" "$ANDROID_USER_HOME"
if [[ ! -f "$ANDROID_AVD_HOME/TulsheApi35.ini" ]]; then
  printf 'no\n' | "$ANDROID_HOME/cmdline-tools/latest/bin/avdmanager" create avd --name TulsheApi35 --package 'system-images;android-35;google_apis;x86_64' --device pixel_5 --path "$ANDROID_AVD_HOME/TulsheApi35.avd"
fi
docker build --build-arg TULSHE_UID="$(id -u)" --build-arg TULSHE_GID="$(id -g)" -f tools/Emulator.Dockerfile -t tulshe-android-emulator:dev .
# HOME below configures the container's actual unprivileged user home. Host HOME
# is read only to locate the existing host ADB key and is never reassigned.
docker run --rm --name tulshe-android-cpu-dev --device=/dev/kvm --group-add="$(stat -c '%g' /dev/kvm)" --user="$(id -u):$(id -g)" --network=host -e ANDROID_HOME -e ANDROID_AVD_HOME -e ANDROID_USER_HOME -e HOME=/tmp/tulshe -e USER=tulshe -e LOGNAME=tulshe -e ADB_VENDOR_KEYS=/keys/adbkey -v "$push_adb_key:/keys/adbkey:ro" -v "$PWD:$PWD" -v "$ANDROID_USER_HOME:/tmp/tulshe" tulshe-android-emulator:dev "$ANDROID_HOME/emulator/emulator" -avd TulsheApi35 -no-metrics -no-window -no-audio -no-boot-anim -gpu swiftshader_indirect -memory 2048 -cores 2 -no-snapshot -port "$push_emulator_port"
