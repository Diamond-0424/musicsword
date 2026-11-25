plugins {
    id("com.android.application")
}

android {
    namespace = "tw.musicsword.phonetest"
    compileSdk = 37

    defaultConfig {
        applicationId = "tw.musicsword.phonetest"
        minSdk = 26
        targetSdk = 36
        versionCode = 1
        versionName = "0.1"
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}
// 刻意不加任何 dependencies：純 Android SDK（Java），離線也能建置。
