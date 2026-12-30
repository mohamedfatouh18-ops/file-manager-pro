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
- Header with the menu button on the left, the title and a subtitle such as "30 مجلد، 3 ملف" beside it, and search and the overflow menu on the right.
- A tab-style location label under the header ("التخزين الداخلي", or the current folder), with the breadcrumb trail underneath it.
- Dense list rows: a filled accent-coloured folder tile or a coloured file icon, the name, "12 عنصر" or the file size, and the Arabic date on the far right.
- Grid view as an alternative, two columns or more depending on the width.
- Navigation drawer on the left, like Solid Explorer, with Arabic right-to-left contents, and collapsible groups: Storage (internal memory with a usage bar and free/total space), quick places, collections (Recent, Photos, Music, Video, Documents, Applications, Trash), and tools (SD/USB, storage analyzer, AI tools, vault, settings).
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

Row menu actions, per item: open in the app, open with another app, share, properties, rename, create a folder or text file inside a folder, pin or unpin a folder, compress to ZIP, extract a ZIP, move to the vault, move to the trash, and install for an APK.

The Settings screen also exposes the two maintenance actions that already existed: clearing the search index and emptying the trash.

## Features

- Solid Explorer style browser: single pane on phones, dual pane on wide screens or on demand, breadcrumb path, back and home, sort, search in the current folder, multi-select with copy, cut, paste, trash, permanent delete, rename, properties, open-with, share and move-to-vault.
- Collections filter the list by kind: recent files, photos, music, video, documents, applications, plus the trash.
- SD card and USB OTG folders through the Storage Access Framework, with persisted access.
- ZIP creation and extraction from the UI: compress the selected items into a zip beside them, or a single item from its row menu; extract a zip into a new folder beside it, from its row menu or by tapping it. Both show a progress dialog with a running file count. Extraction rejects entries that escape the destination folder (including sibling folders whose name starts with the destination name), caps the entry count and the uncompressed size, cleans up everything it wrote when it aborts, and explains any refusal in plain Arabic instead of failing silently.
- Encrypted private vault: AES-256-GCM per file, key derived from the PIN with PBKDF2 (250k iterations, random per-vault salt). Move files in from the file list or import through the system picker, restore them out, delete them.
- Storage analysis you can act on: one plain sentence explains the screen; results are grouped into large files, duplicate images, duplicate files, old files, empty folders and app leftovers, each with a count, a total size and a line saying what it means; every item shows its name, size and folder with a checkbox and a jump to that folder; the selection adds up in items and megabytes; scans show progress, can be stopped, run off the main thread, and nothing is deleted without a confirmation that says it moves to the trash and can be restored.
- Local file index in SQLite with background indexing through WorkManager; its count, a rebuild button and a clear button live in Settings under tools.
- Open-with and share through the app's FileProvider, from the row menu and from the viewer.
- Copy and move with a progress dialog that can be cancelled, and a real choice when the target already has the same name: replace, keep both, or skip.
- Pinned folders at the top of the drawer, added and removed from a folder's row menu.
- Install an APK from inside the app: tapping an APK offers install, and the unknown-sources screen opens if the app is not allowed to install yet.
- Trash that restores, with the retention setting applied when files are moved in.
- In-app image viewer: full screen, pinch to zoom, pan while zoomed, swipe between the images of the current folder, share or open in another app from the top bar.
- In-app video player with the standard media controls; playing a video no longer leaves the app unless you ask it to.
- Search from the header covers the current folder and the SQLite index of the whole storage, and results from other folders show their folder under the name.
- Real icons: thumbnails for images and videos in both list and grid, the installed application icon and label for APK files, and distinct type icons for pdf, office documents, archives, audio, text, code and unknown files.

## Vault details

- Each vault file is `FMV1` magic, 12-byte IV, ciphertext, 16-byte GCM tag. Decryption finishes with `Cipher.doFinal`, so a modified file fails the authentication check and is refused instead of decrypting to partial data.
- The key is held only in memory while the vault is unlocked. It is dropped when the screen is paused or left, and after two minutes without vault activity.
- Vaults created by the older plaintext version are upgraded the first time they are unlocked with the same PIN. A legacy PIN shorter than four digits is accepted during that upgrade, so the upgrade cannot lock the owner out.
- Changing the PIN re-encrypts every item and restores the originals if any step fails.
- Folders are not moved into the vault; a folder selected for the vault is skipped and the app says so.

## No Google services needed

The app has no Google Play services dependency and no bundled ML models. Translation and OCR were removed completely, along with the ML Kit libraries and the coroutines bridge they needed, so nothing in the app phones home for a model and nothing fails on a phone without Google services. Every screen, including the in-app image viewer and video player, works on a Huawei phone with no Google services and no microG.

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

## What the app asks of the system

- All-files access, because a file manager needs it.
- Permission to request package installs, only so tapping an APK can open the system installer. The app itself never installs anything silently.
- Storage Access Framework access only for folders the user picks for SD card or USB.
- No network permission is used by any feature; there is no analytics and no model download.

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
