#!/usr/bin/env python3
"""Extract File Manager Pro sources from *.txt into project/ and apply fixes"""
import re, sys, glob, os, shutil

OUT = "project"

def extract(text):
    lines = text.replace("\r", "").split("\n")
    files, i, n = {}, 0, len(lines)
    head_re = re.compile(r"^(?:###\s*)?`?([A-Za-z0-9_./-]+\.[A-Za-z0-9]+|\.gitignore)`?$")
    fence_re = re.compile(r"^```[a-zA-Z0-9_-]*$")
    while i < n:
        m = head_re.match(lines[i].strip())
        if m:
            j = i + 1
            while j < n and not lines[j].strip():
                j += 1
            if j < n and fence_re.match(lines[j].strip()):
                j += 1
                body = []
                while j < n and not lines[j].strip().startswith("```"):
                    body.append(lines[j])
                    j += 1
                files[m.group(1)] = "\n".join(body).strip() + "\n"
                i = j + 1
                continue
        i += 1
    return files

files = {}
for p in sorted(glob.glob("source/*.txt") + glob.glob("*.txt")):
    with open(p, encoding="utf-8-sig") as f:
        files.update(extract(f.read()))

if not files:
    sys.exit("No source files found in *.txt")

# ---- Fix Settings ambiguity in FilesScreen.kt ----
k = None
for name in files:
    if name.endswith("FilesScreen.kt"):
        k = name
        break

if k:
    s = files[k]
    # Alias android.provider.Settings to AndroidSettings
    s = s.replace(
        "import android.provider.Settings",
        "import android.provider.Settings as AndroidSettings"
    )
    # Use the alias for the permission action
    s = s.replace(
        "Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION",
        "AndroidSettings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION"
    )
    files[k] = s

# ---- Ensure largeHeap in AndroidManifest.xml ----
manifest = "app/src/main/AndroidManifest.xml"
if manifest in files and "android:largeHeap" not in files[manifest]:
    files[manifest] = files[manifest].replace(
        "<application",
        '<application\n        android:largeHeap="true"',
        1
    )

shutil.rmtree(OUT, ignore_errors=True)
for path, body in files.items():
    dst = os.path.join(OUT, path)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with open(dst, "w", encoding="utf-8") as f:
        f.write(body)

print(f"✓ {len(files)} files written to {OUT}")
