#!/bin/sh
# Builds the APK on ubuntu-t. From the repo root on the PC:
#   tar cf - --exclude=node_modules --exclude=dist --exclude=android/app/build app | ssh tygo@ubuntu-t 'sh -s' < ...
# In practice: copy app/ to ~/fragrance-app/work/app (see the README in app/), then run this there:
#   VERSION_CODE=1 VERSION_NAME=0.1.0 sh ~/fragrance-app/work/app/build/build-on-server.sh
# Folders on the server: ~/fragrance-app/work (source, node_modules, Gradle cache), ~/fragrance-app/keys (signing
# key: back it up!), ~/fragrance-app/out (the APKs).
set -eu
base=$HOME/fragrance-app
mkdir -p $base/keys $base/out $base/gradle $base/npm
chmod 700 $base/keys
docker build -q -t fragrance-app-build $base/work/app/build > /dev/null
docker run --rm --memory=3500m --cpus=6 \
  -e HOST_ID="$(id -u):$(id -g)" -e VERSION_CODE="${VERSION_CODE:-1}" -e VERSION_NAME="${VERSION_NAME:-0.1.0}" \
  -v $base/work:/work -v $base/keys:/keys -v $base/out:/work/out \
  -v $base/gradle:/root/.gradle -v $base/npm:/root/.npm \
  fragrance-app-build sh /work/app/build/build.sh
