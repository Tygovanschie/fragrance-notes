#!/bin/sh
# Runs inside the build container (see build-on-server.sh): web app -> Android project -> signed release APK.
# /work/app is the app folder (kept between builds, so node_modules and the Gradle cache stay warm);
# /keys holds the signing key, which never leaves the server (and never goes into git).
set -eu
cd /work/app
npm install --no-audit --no-fund --loglevel=error
npm run build
[ -d android ] || npx cap add android
npm run icons
npx cap sync android > /dev/null

# Gradle within the memory the server can spare.
props=android/gradle.properties
grep -q '^org.gradle.jvmargs' $props && sed -i 's/^org.gradle.jvmargs=.*/org.gradle.jvmargs=-Xmx1536m -Dfile.encoding=UTF-8/' $props \
  || echo 'org.gradle.jvmargs=-Xmx1536m -Dfile.encoding=UTF-8' >> $props

# Version: VERSION_CODE (a whole number that must go up for every APK you install over the old one) and VERSION_NAME.
sed -i "s/versionCode [0-9]*/versionCode ${VERSION_CODE}/; s/versionName \"[^\"]*\"/versionName \"${VERSION_NAME}\"/" android/app/build.gradle

# Only 64-bit ARM (every phone of the last years, all Samsungs): the scanner and text recognition carry native code
# for four processor types, which made the APK 70 MB instead of about 25.
grep -q abiFilters android/app/build.gradle || sed -i "s/^\(\s*\)versionName \(.*\)$/&\n\1ndk { abiFilters 'arm64-v8a' }/" android/app/build.gradle

(cd android && ./gradlew --no-daemon -q assembleRelease)

# Sign: the key is made once, with a random password kept next to it (owner-only files).
if [ ! -f /keys/fragrance-notes.jks ]; then
  head -c 24 /dev/urandom | base64 | tr -d '/+=' > /keys/keystore.pass
  keytool -genkeypair -keystore /keys/fragrance-notes.jks -alias fragrancenotes -keyalg RSA -keysize 4096 -validity 36500 \
    -storepass "$(cat /keys/keystore.pass)" -dname "CN=Fragrance Notes, O=Fragrance Notes" > /dev/null 2>&1
  chmod 600 /keys/fragrance-notes.jks /keys/keystore.pass
fi
in=android/app/build/outputs/apk/release/app-release-unsigned.apk
mkdir -p /work/out
zipalign -f -p 4 $in /tmp/aligned.apk
apksigner sign --ks /keys/fragrance-notes.jks --ks-key-alias fragrancenotes --ks-pass file:/keys/keystore.pass \
  --out /work/out/fragrance-notes-${VERSION_NAME}.apk /tmp/aligned.apk
apksigner verify /work/out/fragrance-notes-${VERSION_NAME}.apk && echo "APK: fragrance-notes-${VERSION_NAME}.apk"
# Give the key and the APK back to the server user (the container runs as root), so they can be backed up without sudo.
chown -R "${HOST_ID:-1000:1000}" /keys /work/out
