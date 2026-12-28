#!/usr/bin/env python3
"""source/*.txt -> project/ + fixes"""
import re, sys, glob, os, shutil

OUT = "project"
NAME = r"(?:[\w.\-]+/)*(?:[\w\-]+(?:\.[\w\-]+)*\.(?:kts|kt|toml|properties|xml|yml|pro)|\.gitignore)"
HEAD = re.compile(r"^(?:###\s*)?`?(" + NAME + r")`?$")
LANG = re.compile(r"^(```)?(kotlin|toml|properties|gitignore|yaml|xml|proguard)$")
STOP = re.compile(r"^(\d\ufe0f?\u20e3|🔟|✅|باقي الأقسام|ملاحظة)")
HEREDOC = re.compile(r"^cat > (\S+) <<'EOF'$")

def extract(text):
    lines = text.replace("\r", "").split("\n")
    files, i, n = {}, 0, len(lines)
    while i < n:
        s = lines[i].strip()
        m = HEREDOC.match(s)
        if m:
            j = i + 1
            body = []
            while j < n and lines[j].strip() != "EOF":
                body.append(lines[j]); j += 1
            files[m[1]] = "\n".join(body).strip() + "\n"
            i = j + 1; continue
        m = HEAD.match(s)
        j = i + 1
        while j < n and not lines[j].strip(): j += 1
        if not (m and j < n and LANG.match(lines[j].strip())):
            i += 1; continue
        j += 1
        while j < n and lines[j].strip() in ("", "نسخ", "تنزيل"): j += 1
        body = []
        while j < n:
            t = lines[j].strip()
            h = HEAD.match(t)
            if STOP.match(t) or HEREDOC.match(t) or t.startswith("```"): break
            if h:
                k = j + 1
                while k < n and not lines[k].strip(): k += 1
                if t.startswith("app/src/") or (k < n and LANG.match(lines[k].strip())): break
            body.append(lines[j]); j += 1
        files[m[1]] = "\n".join(body).strip() + "\n"
        i = j
    return files

files = {}
for p in sorted(glob.glob("source/*.txt") + glob.glob("*.txt")):
    files.update(extract(open(p, encoding="utf-8-sig").read()))
if not files: sys.exit("No source files found in *.txt")

errors = []
def key(end):
    for k in files:
        if k.endswith(end): return k
    errors.append("missing file: " + end)

def rep(end, old, new, regex=False):
    k = key(end)
    if not k: return
    pat = old if regex else re.escape(old)
    files[k], c = re.subn(pat, lambda m: new, files[k], flags=re.S)
    if not c: errors.append(f"not applied: {end}: {old[:60]}")

# ---- build errors ----
rep("libs.versions.toml", r"mlkit-text-recognition-arabic = [^\n]*\n|mlkitArabic = [^\n]*\n", "", True)
rep("app/build.gradle.kts", "    implementation(libs.mlkit.text.recognition.arabic)\n", "")
rep("OcrManager.kt", r"import com\.google\.mlkit\.vision\.text\.ar\.[^\n]*\n|    private val arabic = [^\n]*\n|        val arabicText = [^\n]*\n", "", True)
rep("OcrManager.kt", "listOf(arabicText, latinText)", "listOf(latinText)")
rep("MainActivity.kt", "package com.example.profilemanager\n",
    "@file:OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)\n\npackage com.example.profilemanager\n")
rep("FileEngineRepository.kt", "compareBy { it.sizeBytes }", "compareBy<FileItem> { it.sizeBytes }")
rep("FileEngineRepository.kt", "compareBy { it.lastModified }", "compareBy<FileItem> { it.lastModified }")
rep("ArchiveManager.kt", "h.packSize", "h.fullPackSize")

# ---- translation: ML Kit only ----
for f in ("OpusMtEngine.kt", "ModelDownloader.kt", "WordPieceTokenizer.kt"):
    k = key(f)
    if k: del files[k]
k = key("TranslationManager.kt")
if k: files[k] = '''package com.example.profilemanager.ai

import android.content.Context
import com.google.mlkit.nl.translate.TranslateLanguage
import com.google.mlkit.nl.translate.Translation
import com.google.mlkit.nl.translate.TranslatorOptions
import kotlinx.coroutines.tasks.await

class TranslationManager(@Suppress("UNUSED_PARAMETER") context: Context) {
    suspend fun translate(text: String, toArabic: Boolean): Pair<String, String> {
        val from = if (toArabic) TranslateLanguage.ENGLISH else TranslateLanguage.ARABIC
        val to = if (toArabic) TranslateLanguage.ARABIC else TranslateLanguage.ENGLISH
        val t = Translation.getClient(TranslatorOptions.Builder()
            .setSourceLanguage(from).setTargetLanguage(to).build())
        return try {
            t.downloadModelIfNeeded().await()
            t.translate(text).await() to "ML Kit"
        } catch (e: Exception) {
            "تعذرت الترجمة: ${e.message}" to "ML Kit"
        } finally { t.close() }
    }
}
'''

# ---- AiToolsScreen layout fix ----
rep("AiToolsScreen.kt", r"    LaunchedEffect\(Unit\) \{.*?(?=        OutlinedTextField)",
    "    Column(Modifier.fillMaxSize().padding(12.dp)) {\n", True)

# ---- crashes / wrong results ----
rep("AiEngine.kt", "remove_diacritics=2", "remove_diacritics=1")
rep("AiEngine.kt", 'arrayOf(q, "*$q*", limit.toString())', 'arrayOf(q, "$q*", limit.toString())')
rep("CommandParser.kt", 'text.contains("مؤقت", "temp")',
    '(text.contains("مؤقت") || text.contains("موقت") || text.contains("temp"))')
rep("OfficeViewer.kt", "isNamespaceAware = true", "isNamespaceAware = false")

# ---- security: remove hardcoded PIN 0000 button ----
rep("VaultScreen.kt",
    r"[ \t]*else OutlinedButton\(onClick = \{\s*app\.vaultManager\.setPin\(\"0000\"\)\s*\}\) \{ Text\(\"تعيين\"\) \}\n",
    "", True)

# ---- data-loss protection (storage screen) ----
S = "StorageAnalysisScreen.kt"
rep(S, r"\n        // استعد آخر نتائج من الكاش.*?\n        \}\n(?=    \})", "", True)
rep(S, "forceRefresh: Boolean = false", "forceRefresh: Boolean = true")
rep(S, r"selected = if \(type == ScanType\.QUICK.*?else emptySet\(\)", "selected = emptySet()", True)
rep(S, '"tmp", "temp", "log", "bak", "cache"', '"tmp", "temp", "cache"')
rep(S, "val sim = app.aiEngine.findDuplicateImages(rootPath, 10)", "val sim = app.aiEngine.findDuplicateImages(rootPath, 5)")
rep(S, "sim.map {", "sim.distinctBy { it.duplicate }.map {")
rep(S, "    var currentScanType by remember { mutableStateOf<ScanType?>(null) }\n",
    "    var currentScanType by remember { mutableStateOf<ScanType?>(null) }\n    var confirmDelete by remember { mutableStateOf(false) }\n")
rep(S, r"onClick = \{\s*scope\.launch \{\s*val paths = selected\.toList\(\)\s*repo\.deleteDirectlyPermanently.*?\) \{ Text\(\"حذف نهائي\"\) \}",
    '''onClick = { confirmDelete = true }
                ) { Text("حذف نهائي") }
            }
            if (confirmDelete) AlertDialog(
                onDismissRequest = { confirmDelete = false },
                title = { Text("حذف نهائي") },
                text = { Text("سيحذف ${selected.size} عنصر ولا يمكن استرجاعه. متأكد؟") },
                confirmButton = { TextButton(onClick = {
                    confirmDelete = false
                    scope.launch {
                        val paths = selected.toList()
                        val r = repo.deleteDirectlyPermanently(paths)
                        if (r.isSuccess) {
                            status = "حذف ${paths.size} نهائيا"
                            results = results.filter { it.path !in paths }
                            selected = emptySet()
                        } else status = "فشل الحذف"
                    }
                }) { Text("احذف") } },
                dismissButton = { TextButton(onClick = { confirmDelete = false }) { Text("إلغاء") } }
            )
            Row {''', True)

# ---- settings actually applied ----
M = "MainActivity.kt"
rep(M, "setContent { ProFileManagerTheme { AppRoot() } }", '''setContent {
            val app = applicationContext as ProFileManagerApp
            val s by app.settingsRepository.settingsFlow.collectAsState(initial = null)
            val dark = when (s?.themePreference?.name) {
                "DARK" -> true
                "LIGHT" -> false
                else -> androidx.compose.foundation.isSystemInDarkTheme()
            }
            ProFileManagerTheme(darkTheme = dark) { AppRoot() }
        }''')
rep(M, "repo.listDirectory(currentPath, false,", "repo.listDirectory(currentPath, app.settingsRepository.settingsFlow.first().showHiddenFiles,")
rep(M, "selectedPaths.toList(), 30)", "selectedPaths.value.toList(), app.settingsRepository.settingsFlow.first().trashRetentionDays)")
rep(M, "listOf(item.path), 30)", "listOf(item.path), app.settingsRepository.settingsFlow.first().trashRetentionDays)")

# ---- semantic search: multilingual model (Arabic) ----
E = "SemanticSearchEngine.kt"
rep(E, "private val tokenizer: WordPieceTokenizer by lazy { WordPieceTokenizer(context) }", '''private val tokenizer: UnigramTokenizer by lazy {
        val f = File(context.filesDir, "minilm/tokenizer.json")
        if (!f.exists()) {
            f.parentFile?.mkdirs()
            context.assets.open("minilm/tokenizer.json").use { i -> f.outputStream().use { i.copyTo(it) } }
        }
        UnigramTokenizer.fromFile(f.absolutePath)
    }''')
rep(E, "val (ids, mask) = tokenizer.tokenize(text, 256)", '''val all = tokenizer.encode(text.take(1000))
        val ids = (if (all.size > 128) all.take(127) + tokenizer.eosId else all).map { it.toLong() }.toLongArray()
        val mask = LongArray(ids.size) { 1L }''')
rep("UnigramTokenizer.kt", "ids.add(0, eosId)", "ids.add(0, bosId)")
rep("AndroidManifest.xml", "<application\n", "<application\n        android:largeHeap=\"true\"\n")

# ---- indexing button + search field in AiToolsScreen ----
rep("AiToolsScreen.kt", r"        OutlinedTextField\(\s*value = query", '''        OutlinedButton(onClick = {
            androidx.work.WorkManager.getInstance(context).enqueue(
                androidx.work.OneTimeWorkRequestBuilder<com.example.profilemanager.ai.IndexingWorker>().build())
            status = "بدأت الفهرسة في الخلفية، انتظر قليلا ثم ابحث"
        }) { Text("فهرسة الملفات للبحث الدلالي") }
        Spacer(Modifier.height(8.dp))
        OutlinedTextField(value = query''', True)

# ---- fix refresh() hang in FilesScreen.kt ----
k = key("FilesScreen.kt")
if k:
    files[k], c = re.subn(
        r"    suspend fun refresh\(\) \{.*?\n    \}",
        '''    suspend fun refresh() {
        val s = app.settingsRepository.settingsFlow.first()
        items = repo.listDirectory(currentPath, s.showHiddenFiles)
    }''',
        files[k], flags=re.S, count=1
    )
    if "import kotlinx.coroutines.flow.first" not in files[k]:
        files[k] = files[k].replace(
            "import kotlinx.coroutines.launch",
            "import kotlinx.coroutines.flow.first\nimport kotlinx.coroutines.launch"
        )

# ---- fix Kotlin compilation errors from Build #4 ----
rep("MainActivity.kt", "selectedPaths.toList()", "selectedPaths.value.toList()")

k = key("FilesScreen.kt")
if k:
    files[k], _ = re.subn(
        r"Card\(\s*Modifier\.fillMaxWidth\(\),\s*shape = RoundedCornerShape\(12\.dp\),\s*onClick = \{",
        "Card(\n                onClick = {",
        files[k], count=1
    )
    files[k], _ = re.subn(
        r"(onClick = \{.*?\n\s*}\s*)\n\s*\) \{\s*\n\s*Row\(",
        r"\1,\n                modifier = Modifier.fillMaxWidth(),\n                shape = RoundedCornerShape(12.dp)\n            ) {\n                Row(",
        files[k], count=1, flags=re.S
    )

# remove dummy test
k = key("PerceptualHashTest.kt")
if k: del files[k]

shutil.rmtree(OUT, ignore_errors=True)
for path, body in files.items():
    dst = os.path.join(OUT, path)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    open(dst, "w", encoding="utf-8").write(body)
print(f"{len(files)} files written")
if errors: sys.exit("\n".join(errors))
