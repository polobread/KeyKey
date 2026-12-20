import org.gradle.api.tasks.compile.JavaCompile
import org.gradle.api.tasks.Exec
import org.gradle.process.CommandLineArgumentProvider
import org.gradle.api.provider.Provider
import org.gradle.api.file.Directory
import org.gradle.api.tasks.InputFiles
import org.gradle.api.file.FileCollection
import org.gradle.api.tasks.InputDirectory
import org.gradle.api.tasks.PathSensitive
import org.gradle.api.tasks.PathSensitivity

plugins {
    id("com.android.application")
}

class GuanyinmaNdkArguments(
    @get:InputDirectory @get:PathSensitive(PathSensitivity.NONE)
    val directory: Provider<Directory>
) : CommandLineArgumentProvider {
    override fun asArguments(): Iterable<String> = listOf("--ndk", directory.get().asFile.absolutePath)
}

class AndroidRuntimeNoticeArguments(
    @get:InputFiles @get:PathSensitive(PathSensitivity.NONE)
    val artifacts: FileCollection
) : CommandLineArgumentProvider {
    override fun asArguments(): Iterable<String> = artifacts.files.sortedBy { it.absolutePath }
        .flatMap { listOf("--android-runtime-artifact", it.absolutePath) }
}

val keyKeyVersionName = providers.gradleProperty("keykeyVersionName").getOrElse("1.5.6")
val keyKeyVersionCode = providers.gradleProperty("keykeyVersionCode")
    .map(String::toInt)
    .getOrElse(1_005_006)
val releaseKeystorePath = providers.environmentVariable("ANDROID_KEYSTORE_PATH")
val releaseKeystorePassword = providers.environmentVariable("ANDROID_KEYSTORE_PASSWORD")
val releaseKeyAlias = providers.environmentVariable("ANDROID_KEY_ALIAS")
val releaseKeyPassword = providers.environmentVariable("ANDROID_KEY_PASSWORD")
val releaseSigningValues = listOf(
    releaseKeystorePath,
    releaseKeystorePassword,
    releaseKeyAlias,
    releaseKeyPassword
)
val releaseSigningValueCount = releaseSigningValues.count { it.isPresent }
check(releaseSigningValueCount == 0 || releaseSigningValueCount == releaseSigningValues.size) {
    "ANDROID_KEYSTORE_PATH, ANDROID_KEYSTORE_PASSWORD, ANDROID_KEY_ALIAS, and " +
        "ANDROID_KEY_PASSWORD must be set together."
}
val hasReleaseSigning = releaseSigningValueCount == releaseSigningValues.size

android {
    namespace = "tw.chichi77.keykey.android"
    ndkVersion = "25.2.9519653"
    externalNativeBuild {
        cmake {
            path = file("src/main/cpp/CMakeLists.txt")
            version = "3.22.1"
        }
    }
    compileSdk {
        version = release(36) {
            minorApiLevel = 1
        }
    }

    defaultConfig {
        applicationId = "tw.chichi77.keykey.android.kitkat"
        minSdk = 19
        multiDexEnabled = true
        targetSdk = 36
        versionCode = keyKeyVersionCode
        versionName = keyKeyVersionName

        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        ndk { abiFilters += listOf("armeabi-v7a") }
        externalNativeBuild {
            cmake {
                arguments += listOf(
                    "-DGUANYINMA_RUST_ROOT=" + layout.buildDirectory.dir("generated/guanyinma-rust").get().asFile.absolutePath,
                    "-DANDROID_STL=c++_static"
                )
            }
        }
    }

    packaging { jniLibs { useLegacyPackaging = true } }

    signingConfigs {
        getByName("debug") { storeFile = rootProject.file(providers.environmentVariable("KEYKEY_KITKAT_KEYSTORE").get()) }
        if (hasReleaseSigning) {
            create("release") {
                storeFile = file(releaseKeystorePath.get())
                storePassword = releaseKeystorePassword.get()
                keyAlias = releaseKeyAlias.get()
                keyPassword = releaseKeyPassword.get()
            }
        }
    }

    buildTypes {
        release {
            signingConfig = signingConfigs.getByName("debug")
        }
    }

    compileOptions {
        isCoreLibraryDesugaringEnabled = true
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    sourceSets["main"].assets.directories.add("build/generated/associatedPhraseAssets")
    sourceSets["main"].assets.directories.add("build/generated/associatedPhraseIndexAssets")
    sourceSets["main"].assets.directories.add("build/generated/smartMandarinAssets")
    sourceSets["main"].assets.directories.add("build/generated/guanyinmaLicenseAssets")
    sourceSets["main"].assets.directories.add("build/generated/simplifiedChineseAssets")
}

val guanyinmaCoreDirectory = layout.projectDirectory.dir("../../../Guanyinma")
val guanyinmaRustDirectory = layout.buildDirectory.dir("generated/guanyinma-rust")
val guanyinmaHostDirectory = layout.buildDirectory.dir("guanyinma-host-jni")
val guanyinmaPython = providers.environmentVariable("PYTHON3").orNull?.let { listOf(it) }
    ?: if (System.getProperty("os.name").startsWith("Windows", ignoreCase = true)) listOf("py", "-3") else listOf("python3")
val guanyinmaHostLibrary = guanyinmaHostDirectory.map { it.file(System.mapLibraryName("keykey_guanyinma")) }

val generateGuanyinmaNotices by tasks.registering(Exec::class) {
    dependsOn("buildGuanyinmaAndroid")
    argumentProviders.add(GuanyinmaNdkArguments(androidComponents.sdkComponents.ndkDirectory))
    argumentProviders.add(AndroidRuntimeNoticeArguments(configurations.getByName("coreLibraryDesugaring").filter { it.name == "desugar_jdk_libs-2.1.5.jar" } + configurations.getByName("debugRuntimeClasspath")))
    val archives = listOf("armeabi-v7a" to "armv7-linux-androideabi")
    val archiveArguments = archives.flatMap { (abi, target) -> listOf("--runtime-archive",
        guanyinmaRustDirectory.get().file("$abi/libguanyinma.a").asFile.absolutePath, "--rust-target", target) }
    inputs.files(archives.map { (abi, _) -> guanyinmaRustDirectory.get().file("$abi/libguanyinma.a") })
    commandLine(guanyinmaPython + listOf(
        guanyinmaCoreDirectory.file("tools/package-runtime-notices.py").asFile.absolutePath,
        "--platform", "android",
        "--output", layout.buildDirectory.file("generated/guanyinmaLicenseAssets/licenses/Guanyinma-Notices.txt").get().asFile.absolutePath,
        "--audit-output", layout.buildDirectory.file("reports/licenses/Guanyinma-Notices.audit.json").get().asFile.absolutePath
    ) + archiveArguments)
    inputs.files(guanyinmaCoreDirectory.asFileTree.matching {
        include("Cargo.toml", "Cargo.lock", "rust-toolchain.toml", "LICENSE.txt", "LICENSES/**", "tools/package-runtime-notices.py", "tools/mobile_runtime_notices.py", "tools/android_runtime_notices.py", "tools/android-runtime-license-review.json")
    })
    inputs.files(layout.projectDirectory.dir("../../../..").asFileTree.matching {
        include("LICENSE.txt", "LICENSING.md", "THIRD-PARTY-NOTICES.md", "LICENSES/**",
                "DataSource/McBopomofo/LICENSE.txt", "DataSource/AISyntheticBigram/LICENSE.txt",
                "DataSource/chichi77Collection/LICENSE.txt", "Source/Loaders/Android-IME/LICENSE.txt")
    })
    outputs.files(layout.buildDirectory.file("generated/guanyinmaLicenseAssets/licenses/Guanyinma-Notices.txt"),
        layout.buildDirectory.file("generated/guanyinmaLicenseAssets/licenses/Guanyinma-Notices.json"),
        layout.buildDirectory.file("reports/licenses/Guanyinma-Notices.audit.json"))
}

val buildGuanyinmaAndroid by tasks.registering(Exec::class) {
    commandLine(guanyinmaPython + listOf(
        guanyinmaCoreDirectory.file("tools/build-android-core.py").asFile.absolutePath,
        "--output", guanyinmaRustDirectory.get().asFile.absolutePath, "--api", "19", "--abis", "armeabi-v7a"
    ))
    argumentProviders.add(GuanyinmaNdkArguments(androidComponents.sdkComponents.ndkDirectory))
    inputs.files(guanyinmaCoreDirectory.asFileTree.matching {
        include("Cargo.toml", "Cargo.lock", "rust-toolchain.toml", "build.rs", "src/**", "include/**", "tools/build-android-core.py")
    })
    inputs.files(layout.projectDirectory.dir("../../../Shared").asFileTree.matching { include("Cangjie*Data.h") })
    outputs.files(listOf("armeabi-v7a").map {
        guanyinmaRustDirectory.get().file("$it/libguanyinma.a")
    })
}

val buildGuanyinmaHostJNI by tasks.registering(Exec::class) {
    inputs.property("jniJavaHome", System.getProperty("java.home"))
    inputs.property("jniHostOS", System.getProperty("os.name"))
    inputs.property("jniHostArchitecture", System.getProperty("os.arch"))
    commandLine(guanyinmaPython + listOf(
        guanyinmaCoreDirectory.file("tools/build-android-host-jni.py").asFile.absolutePath,
        "--output", guanyinmaHostDirectory.get().asFile.absolutePath,
        "--java-home", System.getProperty("java.home")
    ))
    inputs.files(guanyinmaCoreDirectory.asFileTree.matching {
        include("Cargo.toml", "Cargo.lock", "rust-toolchain.toml", "build.rs", "src/**", "include/**", "tools/build-android-host-jni.py")
    })
    inputs.file(layout.projectDirectory.file("src/main/cpp/guanyinma_jni.cpp"))
    inputs.files(layout.projectDirectory.dir("../../../Shared").asFileTree.matching { include("Cangjie*Data.h") })
    outputs.file(guanyinmaHostLibrary)
}

// Unit tests prepare only the host JNI library. Device archives are required
// solely by AGP's native configure/build tasks, keeping JVM checks independent.
tasks.configureEach {
    if (name.startsWith("configureCMake") || name.startsWith("buildCMake") || name.startsWith("externalNativeBuild")) {
        dependsOn(buildGuanyinmaAndroid)
    }
}

val categorizedCollectionDirectory =
    layout.projectDirectory.dir("../../../../DataSource/chichi77Collection")
val generatedCollectionDirectory =
    layout.buildDirectory.dir("generated/associatedPhraseAssets/collections")

val generateAssociatedPhraseAssets by tasks.registering(Sync::class) {
    from(layout.projectDirectory.file("../../../../DataSource/AssociatedPhraseCollectionNames.tsv")) {
        rename { "display-names.tsv" }
    }
    from(layout.projectDirectory.file("../../../../DataSource/McBopomofo/phrase.occ")) {
        rename { "McBopomofo.occ" }
    }
    from(categorizedCollectionDirectory) {
        include("phrase.*.tsv")
    }
    into(generatedCollectionDirectory)
}

val compileDictionaryCompiler by tasks.registering(JavaCompile::class) {
    source = fileTree("tools") { include("DictionaryCompiler.java") }
    classpath = files()
    destinationDirectory.set(layout.buildDirectory.dir("dictionaryCompiler/classes"))
    options.release.set(17)
}

val generatedIndexedDictionaryDirectory =
    layout.buildDirectory.dir("generated/associatedPhraseIndexAssets")

val smartMandarinDatabase =
    layout.projectDirectory.file("../../../Distributions/Takao/CookedDatabase/KeyKey.db")
val smartMandarinVerifier =
    layout.projectDirectory.file(
        "../../../Distributions/Takao/DatabaseCooker/verify-smart-mandarin-db.py"
    )
val smartMandarinModelHelper =
    layout.projectDirectory.file(
        "../../../Distributions/Takao/DatabaseCooker/smart_mandarin_model.py"
    )
val smartMandarinModelManifest =
    layout.projectDirectory.file(
        "../../../../DataSource/AISyntheticBigram/smart-mandarin-model-manifest.json"
    )

val verifySmartMandarinDatabase by tasks.registering(Exec::class) {
    val python = providers.environmentVariable("PYTHON3").orNull
    if (python != null) {
        commandLine(python, smartMandarinVerifier.asFile, smartMandarinDatabase.asFile)
    } else if (System.getProperty("os.name").startsWith("Windows", ignoreCase = true)) {
        commandLine("py", "-3", smartMandarinVerifier.asFile, smartMandarinDatabase.asFile)
    } else {
        commandLine("python3", smartMandarinVerifier.asFile, smartMandarinDatabase.asFile)
    }
    inputs.files(
        smartMandarinDatabase,
        smartMandarinVerifier,
        smartMandarinModelHelper,
        smartMandarinModelManifest,
    )
}

val generateSmartMandarinAssets by tasks.registering(Exec::class) {
    dependsOn(verifySmartMandarinDatabase)
    val generator = layout.projectDirectory.file("tools/build-xperiapro-unigram-assets.py")
    val output = layout.buildDirectory.dir("generated/smartMandarinAssets")
    inputs.files(generator, smartMandarinDatabase)
    outputs.files(output.map { it.file("KeyKey.db") }, output.map { it.file("KeyKey.db.sha256") })
    commandLine(guanyinmaPython + listOf(generator.asFile.absolutePath,
        smartMandarinDatabase.asFile.absolutePath, output.get().asFile.absolutePath))
}

val generateIndexedDictionaryAssets by tasks.registering(JavaExec::class) {
    dependsOn(compileDictionaryCompiler)
    classpath = files(compileDictionaryCompiler.flatMap { it.destinationDirectory })
    mainClass.set("DictionaryCompiler")
    args(
        generatedIndexedDictionaryDirectory.get().asFile.absolutePath,
        layout.projectDirectory.file("../../../../DataSource/McBopomofo/phrase.occ").asFile.absolutePath,
        categorizedCollectionDirectory.asFile.absolutePath
    )
    inputs.files(
        layout.projectDirectory.file("../../../../DataSource/McBopomofo/phrase.occ"),
        categorizedCollectionDirectory.asFileTree.matching { include("phrase.*.tsv") }
    )
    outputs.dir(generatedIndexedDictionaryDirectory)
}

val generateSimplifiedChineseAssets by tasks.registering(Sync::class) {
    from(layout.projectDirectory.file("../../Linux-IME/data/tc2sc.cin"))
    into(layout.buildDirectory.dir("generated/simplifiedChineseAssets"))
}

tasks.named("preBuild").configure {
    dependsOn(generateSimplifiedChineseAssets)
    dependsOn(generateGuanyinmaNotices)
    dependsOn(generateAssociatedPhraseAssets)
    dependsOn(generateIndexedDictionaryAssets)
    dependsOn(generateSmartMandarinAssets)
}

tasks.withType<Test>().configureEach {
    dependsOn(buildGuanyinmaHostJNI)
    inputs.file(guanyinmaHostLibrary).withPropertyName("guanyinmaHostLibrary").withPathSensitivity(PathSensitivity.NONE)
    inputs.file(smartMandarinDatabase).withPropertyName("guanyinmaSharedModel").withPathSensitivity(PathSensitivity.NONE)
    systemProperty("keykey.guanyinma.library", guanyinmaHostLibrary.get().asFile.absolutePath)
    systemProperty("keykey.guanyinma.python", guanyinmaPython.first())
    systemProperty("keykey.guanyinma.integration", "true")
    dependsOn(generateAssociatedPhraseAssets)
    dependsOn(generateIndexedDictionaryAssets)
    dependsOn(generateSmartMandarinAssets)
    systemProperty("keykey.smart.database", smartMandarinDatabase.asFile.absolutePath)
    systemProperty(
        "keykey.associated.collections",
        generatedCollectionDirectory.get().asFile.absolutePath
    )
    systemProperty(
        "keykey.associated.indexes",
        generatedIndexedDictionaryDirectory.get().dir("collections").asFile.absolutePath
    )
}

dependencies {
    coreLibraryDesugaring("com.android.tools:desugar_jdk_libs:2.1.5")
    implementation("androidx.multidex:multidex:2.0.1")
    testImplementation("junit:junit:4.13.2")
    // Android supplies org.json in production; host JVM tests need real parsing.
    testImplementation("org.json:json:20260814")
    androidTestImplementation("androidx.test:runner:1.7.0")
    androidTestImplementation("androidx.test.ext:junit:1.3.0")
}
