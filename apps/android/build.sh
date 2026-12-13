#!/usr/bin/env bash
# Build manual do APK (sem Gradle): aapt2 -> javac -> d8 -> zipalign -> apksigner.
# Requer toolchain em ~/workspace/android-toolchain (JDK 17 + SDK platform 34 +
# build-tools 34) ou defina ANDROID_TOOLCHAIN / JAVA_HOME / ANDROID_SDK.
set -euo pipefail
cd "$(dirname "$0")"

TOOLCHAIN="${ANDROID_TOOLCHAIN:-$HOME/workspace/android-toolchain}"
export JAVA_HOME="${JAVA_HOME:-$TOOLCHAIN/jdk}"
SDK="${ANDROID_SDK:-$TOOLCHAIN/sdk}"
BT="$SDK/build-tools/34.0.0"
ANDROID_JAR="$SDK/platforms/android-34/android.jar"
export PATH="$JAVA_HOME/bin:$PATH"

BUILD=build
rm -rf "$BUILD"
mkdir -p "$BUILD/gen" "$BUILD/classes" "$BUILD/dex"

echo "== aapt2 compile/link =="
"$BT/aapt2" compile --dir res -o "$BUILD/compiled.zip"
"$BT/aapt2" link -o "$BUILD/unsigned.apk" \
  -I "$ANDROID_JAR" \
  --manifest AndroidManifest.xml \
  -A assets \
  --java "$BUILD/gen" \
  --min-sdk-version 26 --target-sdk-version 34 \
  "$BUILD/compiled.zip"

echo "== javac =="
find src "$BUILD/gen" -name '*.java' > "$BUILD/sources.txt"
javac -encoding UTF-8 -source 8 -target 8 -bootclasspath "$ANDROID_JAR" \
  -d "$BUILD/classes" @"$BUILD/sources.txt"

echo "== d8 =="
"$BT/d8" --lib "$ANDROID_JAR" --min-api 26 --output "$BUILD/dex" \
  $(find "$BUILD/classes" -name '*.class')

echo "== empacotar + zipalign =="
(cd "$BUILD/dex" && zip -q ../unsigned.apk classes.dex)
"$BT/zipalign" -f -p 4 "$BUILD/unsigned.apk" "$BUILD/aligned.apk"

echo "== assinar (chave debug) =="
if [ ! -f debug.keystore ]; then
  keytool -genkeypair -keystore debug.keystore -storepass android -keypass android \
    -alias androiddebugkey -keyalg RSA -keysize 2048 -validity 10000 \
    -dname "CN=Android Debug,O=Beyond Studio AI,C=BR"
fi
"$BT/apksigner" sign --ks debug.keystore --ks-pass pass:android \
  --key-pass pass:android --out "$BUILD/beyond-studio-ai.apk" "$BUILD/aligned.apk"

echo "== verificar =="
"$BT/apksigner" verify --verbose "$BUILD/beyond-studio-ai.apk" | head -5
"$BT/aapt2" dump badging "$BUILD/beyond-studio-ai.apk" | head -8
ls -lh "$BUILD/beyond-studio-ai.apk"
echo "APK pronto: $PWD/$BUILD/beyond-studio-ai.apk"
