# File Manager Pro

Android file manager built with Kotlin, Jetpack Compose and Material 3, Arabic first and right to left, styled after Solid Explorer.

## Version

- App version: **2.3.0** (versionCode 5)
- Minimum Android: **7.0 (API 24)**
- Build: Gradle 8.11.1, JDK 17, compileSdk 35
- Two storage flavors: **legacy** (targetSdk 29, for Android 10) and **modern** (targetSdk 35)
- Per-architecture APKs: arm64-v8a and armeabi-v7a

The version number is the same in `app/build.gradle.kts`, in the Settings screen and in this file.

## Look

- Dark by default, near-black background and dark surfaces, with a selectable accent colour.
- Header with the current title, a subtitle such as "30 مجلد، 3 ملف", a hamburger, search and an overflow menu.
- A tab-style location label under the header ("التخزين الداخلي", or the current folder), with the breadcrumb trail underneath it.
- Dense list rows: a filled accent-coloured folder tile or a coloured file icon, the name, "12 عنصر" or the file size, and the Arabic date on the far right.
- Grid view as an alternative, two columns or more depending on the width.
- Navigation drawer with collapsible groups: Storage (internal memory with a usage bar and free/total space), quick places, collections (Recent, Photos, Music, Video, Documents, Applications, Trash), and tools (SD/USB, storage analyzer, AI tools, vault, settings).
- Round orange floating button that creates a folder or a text file.
- Overflow menu: Select all, Properties, View options, Filter, Folder options, Operations.
- Dual pane on wide screens or on demand, with breadcrumbs and lifecycle-aware refresh.
- Back walks up one step: drawer, then nested screen, then search, selection, trash and parent folder; the app only exits at the internal-storage root.

## Settings

Every item below is stored through `SettingsRepository` and takes effect immediately; none of them is a dead toggle.

| Setting | Values |
| --- | --- |
| Theme | System, Light, Dark (dark is the default) |
| Accent colour | Blue, Teal, Orange, Green, Purple, Red |
| Layout | List or grid |
| Row density | Compact, Normal, Comfortable (row height and icon size) |
| Show dates | On or off, in list and grid |
| Show item counts and sizes | On or off |
| Folder icon style | Filled accent tile or outlined icon |
| File icon style | Type colours or monochrome |
| Dual pane on open | On or off (ignored on narrow phones) |
| Start screen | Files, Storage, AI tools, Analysis, Vault, Settings |
| Default sort | Name A-Z, Name Z-A, Largest, Newest, Type |
| Show hidden files | On or off |
| Default folder | Any existing path, or empty for internal storage |
| Trash retention | 7, 14, 30 or 90 days |
| Confirm before permanent delete | On or off |

The Settings screen also exposes the two maintenance actions that already existed: clearing the search index and emptying the trash.

## Features

- Solid Explorer style browser: single pane on phones, dual pane on wide screens or on demand, breadcrumb path, back and home, sort, search in the current folder, multi-select with copy, cut, paste, trash, permanent delete, rename, properties, open-with, share and move-to-vault.
- Collections filter the list by kind: recent files, photos, music, video, documents, applications, plus the trash.
- SD card and USB OTG folders through the Storage Access Framework, with persisted access.
- ZIP creation and extraction. Extraction rejects entries that escape the destination folder (including sibling folders whose name starts with the destination name), caps the entry count and the uncompressed size, and removes everything it wrote when it aborts.
- Encrypted private vault: AES-256-GCM per file, key derived from the PIN with PBKDF2 (250k iterations, random per-vault salt). Move files in from the file list or import through the system picker, restore them out, delete them.
- Storage analysis: usage bar, large and junk files, empty folders, and byte-identical duplicate images found by SHA-256.
- Local file index in SQLite with background indexing through WorkManager.
- Open-with and share through the app's FileProvider.

## Vault details

- Each vault file is `FMV1` magic, 12-byte IV, ciphertext, 16-byte GCM tag. Decryption finishes with `Cipher.doFinal`, so a modified file fails the authentication check and is refused instead of decrypting to partial data.
- The key is held only in memory while the vault is unlocked. It is dropped when the screen is paused or left, and after two minutes without vault activity.
- Vaults created by the older plaintext version are upgraded the first time they are unlocked with the same PIN. A legacy PIN shorter than four digits is accepted during that upgrade, so the upgrade cannot lock the owner out.
- Changing the PIN re-encrypts every item and restores the originals if any step fails.
- Folders are not moved into the vault; a folder selected for the vault is skipped and the app says so.

## What does not work without Google services

The app itself runs without Google Play services: browsing, the vault, ZIP, storage analysis, the SQLite index, the drawer and every setting work.

Two tools depend on ML Kit and need Google Play services on the device:

- **Translation** (English to Arabic and back).
- **OCR** (Latin script text recognition). Arabic OCR is not supported at all, with or without Play services.

On a Huawei phone with no Google services and no working microG these two screens will fail with an error message rather than crash. Everything else is unaffected.

## Build

The Android source tree lives in `source/project.txt`. `build.py` extracts it into `project/` and does nothing else: there are no generated overrides and no second copy of any file.

```bash
python3 build.py
cd project
gradle --no-daemon testLegacyDebugUnitTest testModernDebugUnitTest
gradle --no-daemon assembleLegacyDebug assembleModernDebug
```

APKs land in `project/app/build/outputs/apk/<flavor>/debug/`. Use the **legacy** APK on Android 10, where it opts into the legacy external storage model, and the **modern** APK on newer Android versions.

The GitHub Actions workflow in `.github/workflows/build.yml` runs the unit tests and both debug builds on every push that touches the sources, and uploads the APKs as a build artifact. It fails if `build.py` ever grows an overrides table again.

## Tests

JVM unit tests, no device needed:

- `ArchiveManagerTest`: round trip, `../` zip slip, sibling-prefix escape, entry-count cap, size cap, and no leftovers after an aborted extraction.
- `VaultCryptoTest`: encrypt and decrypt round trip, tamper detection, wrong key, legacy plaintext migration, and re-encryption after a PIN change.

What the tests do not cover: anything that needs an Android `Context`, such as `VaultManager` reading preferences, the document picker, and every Compose screen. Those are exercised only by installing the APK.

## Security notes

- The vault PIN is not a replacement for the device lock screen. Keep a separate backup of anything important.
- The app asks for all-files access because a file manager needs it. Grant it only if you trust the app.
- Release builds from CI are unsigned unless a signing configuration is added by the maintainer.
- The app is not backed up (`allowBackup=false`), and cleartext traffic is disabled.

## Repository layout

```
source/project.txt          every Android source file, one fenced block each
build.py                    extracts source/project.txt into project/
.github/workflows/build.yml tests and builds both flavors
```
