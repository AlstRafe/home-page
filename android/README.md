# Hangar for Android

The sites (https://haruxera.duckdns.org/) in their own window on Android: a Trusted Web Activity (Chrome
shows the site full screen, without the browser around it). Kotlin, built by CI (`.github/workflows/android.yml`):
the APK is the artifact **Hangar-android** of the run.

- `HangarActivity.kt`: opens the site in the phone's language (`?lang=ja|ko|en-GB|zh-TW`, then the site's `lang` cookie)
- The address bar disappears once the site vouches for the app: `/.well-known/assetlinks.json` with the SHA-256 of
  the signing key. That needs one fixed key: the repository secrets `ANDROID_KEYSTORE` (base64 of the keystore,
  key alias `hangar`) and `ANDROID_KEYSTORE_PASSWORD`. Without them every build has its own throwaway key, the
  app works with the address shown, and a new build installs as another app.
- iPhone: not here. An iOS app needs a Mac with Xcode and an Apple Developer account (99 USD a year).

Build on a PC: Android Studio, or `gradle assembleRelease` (Gradle 9.9.4, JDK 25, Android SDK 37) in this folder.
