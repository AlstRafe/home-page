plugins {
    id("com.android.application")
}

// Signing: with the secret keystore (CI: ANDROID_KEYSTORE as base64, ANDROID_KEYSTORE_PASSWORD) every build is
// the same app to Android, so a new one installs over the old one; without it the build is signed with a
// throwaway key (fine to try, but each build then installs as a different app).
val keystore = System.getenv("ANDROID_KEYSTORE_FILE")?.let { file(it) }?.takeIf { it.isFile }

android {
    namespace = "org.duckdns.haruxera.hangar"
    compileSdk = 37

    defaultConfig {
        applicationId = "org.duckdns.haruxera.hangar"
        minSdk = 26
        targetSdk = 37
        versionCode = (System.getenv("GITHUB_RUN_NUMBER") ?: "1").toInt()
        versionName = "1." + (System.getenv("GITHUB_RUN_NUMBER") ?: "0")
        // The public site; the app is its window (sites.toml, homepage/__init__.py manifest)
        manifestPlaceholders["host"] = "haruxera.duckdns.org"
    }

    signingConfigs {
        if (keystore != null) {
            create("release") {
                storeFile = keystore
                storePassword = System.getenv("ANDROID_KEYSTORE_PASSWORD")
                keyAlias = "hangar"
                keyPassword = System.getenv("ANDROID_KEYSTORE_PASSWORD")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"))
            signingConfig = if (keystore != null) signingConfigs.getByName("release") else signingConfigs.getByName("debug")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    implementation("com.google.androidbrowserhelper:androidbrowserhelper:2.8.0")
    testImplementation("junit:junit:4.13.2")
}
