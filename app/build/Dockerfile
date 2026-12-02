# The Android build environment for the app (Java 21, Node 22, Android SDK 35), built once on ubuntu-t and reused.
# Used by app/build/build-on-server.sh; nothing of it ends up in the APK except what Gradle compiles.
FROM eclipse-temurin:21-jdk-jammy
ENV ANDROID_HOME=/opt/android ANDROID_SDK_ROOT=/opt/android
RUN apt-get update && apt-get install -y --no-install-recommends curl unzip xz-utils ca-certificates git \
    && rm -rf /var/lib/apt/lists/*
RUN curl -fsSL https://nodejs.org/dist/v22.12.0/node-v22.12.0-linux-x64.tar.xz | tar -xJ -C /opt \
    && ln -s /opt/node-v22.12.0-linux-x64/bin/node /opt/node-v22.12.0-linux-x64/bin/npm /opt/node-v22.12.0-linux-x64/bin/npx /usr/local/bin/
RUN mkdir -p $ANDROID_HOME/cmdline-tools \
    && curl -fsSL -o /tmp/tools.zip https://dl.google.com/android/repository/commandlinetools-linux-11076708_latest.zip \
    && unzip -q /tmp/tools.zip -d $ANDROID_HOME/cmdline-tools && mv $ANDROID_HOME/cmdline-tools/cmdline-tools $ANDROID_HOME/cmdline-tools/latest \
    && rm /tmp/tools.zip
# The SDK licence is accepted here (Tygo agreed on 2026-12-02).
RUN yes | $ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager --licenses > /dev/null \
    && $ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager "platform-tools" "platforms;android-36" "build-tools;36.0.0" "build-tools;35.0.0" > /dev/null
ENV PATH=$PATH:/opt/android/build-tools/36.0.0
WORKDIR /work/app
