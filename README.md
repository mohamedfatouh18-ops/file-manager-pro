# File Manager Pro

A modern Android file manager built with Kotlin, Jetpack Compose and Material 3, with a right-to-left Arabic-first interface.

## Current release line

- App version: **2.1.0**
- Android minimum: **Android 7.0 (API 24)**
- Target SDK: **35**
- Build: **Gradle 8.11.1 / JDK 17**

## Features

- Browse folders and files with sorting, quick search, selection and file details.
- Create folders and text files; rename, copy, move, share and preview supported files.
- Trash with restore and configurable retention.
- ZIP creation and extraction with path traversal protection, entry-count limits and extraction-size limits.
- Private vault with PIN-derived key material and AES-256-GCM encryption for new imports.
- Storage usage analysis, large/junk file scanning and duplicate-image analysis.
- Latin-script OCR, Arabic/English translation utilities, indexed local file search and background indexing.
- Arabic RTL layout, Material 3 light/dark/system themes.

## Build

The repository stores the Android source tree in `source/project.txt`. The build script extracts it into `project/` and applies generated source overrides.

```bash
python3 build.py
cd project
gradle --no-daemon testDebugUnitTest assembleDebug assembleRelease
```

The GitHub Actions workflow performs the same generation, downloads the multilingual semantic model, runs unit tests and publishes separate ARM64 and ARMv7 Debug and Release APK artifacts to avoid bundling unused CPU architectures.

## Security notes

- The vault encrypts newly imported regular files with AES-GCM; folder imports are currently skipped rather than stored unencrypted. Legacy vault files are migrated when the vault is unlocked with the previous PIN.
- The vault PIN is not a substitute for a device lock screen. Keep a separate backup of important files.
- Android's all-files access permission is used for core file-manager functionality and should be granted only if you trust the app.
- Release APKs built by CI are unsigned unless a release-signing configuration is supplied by the maintainer.

## Development

Work is carried out on feature branches and reviewed before merging into `main`. Do not commit signing keys, passwords, API keys or personal files.