#!/usr/bin/env python3
"""Extract File Manager Pro sources from *.txt into project/ and apply v2.1 upgrades"""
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

OVERRIDES = {
    "app/src/main/AndroidManifest.xml": r'''<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android">
    <uses-permission android:name="android.permission.READ_EXTERNAL_STORAGE" android:maxSdkVersion="32" />
    <uses-permission android:name="android.permission.WRITE_EXTERNAL_STORAGE" android:maxSdkVersion="29" />
    <uses-permission android:name="android.permission.MANAGE_EXTERNAL_STORAGE" />

    <application
        android:name=".ProFileManagerApp"
        android:allowBackup="false"
        android:label="File Manager Pro"
        android:icon="@drawable/ic_launcher"
        android:roundIcon="@drawable/ic_launcher"
        android:usesCleartextTraffic="false"
        android:largeHeap="true"
        android:requestLegacyExternalStorage="true"
        android:theme="@style/Theme.FileManagerPro">
        <activity
            android:name=".MainActivity"
            android:exported="true">
            <intent-filter>
                <action android:name="android.intent.action.MAIN" />
                <category android:name="android.intent.category.LAUNCHER" />
            </intent-filter>
        </activity>

        <provider
            android:name="androidx.core.content.FileProvider"
            android:authorities="${applicationId}.fileprovider"
            android:exported="false"
            android:grantUriPermissions="true">
            <meta-data
                android:name="android.support.FILE_PROVIDER_PATHS"
                android:resource="@xml/file_paths" />
        </provider>
    </application>
</manifest>
''',
    "app/src/main/res/xml/file_paths.xml": r'''<?xml version="1.0" encoding="utf-8"?>
<paths>
    <external-path name="external_files" path="." />
    <files-path name="files" path="." />
    <cache-path name="cache" path="." />
</paths>
''',
    "app/src/main/java/com/example/profilemanager/data/VaultManager.kt": r'''package com.example.profilemanager.data

import android.content.Context
import android.net.Uri
import android.provider.OpenableColumns
import android.util.Base64
import java.io.BufferedInputStream
import java.io.BufferedOutputStream
import java.io.DataInputStream
import java.io.DataOutputStream
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.security.MessageDigest
import java.security.SecureRandom
import javax.crypto.Cipher
import javax.crypto.CipherInputStream
import javax.crypto.CipherOutputStream
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.PBEKeySpec
import javax.crypto.spec.SecretKeySpec

/**
 * Private file vault. New imports are encrypted with AES-256-GCM.
 * The encryption key is derived from the user's PIN and a random salt.
 */
class VaultManager(private val context: Context) {
    private val prefs = context.getSharedPreferences("vault_prefs", Context.MODE_PRIVATE)
    private val vaultDir = File(context.filesDir, "vault").apply { mkdirs() }
    @Volatile private var activeKey: SecretKeySpec? = null

    private val random = SecureRandom()
    private val magic = byteArrayOf(0x46, 0x4D, 0x56, 0x31) // FMV1
    private val saltKey = "pin_salt"
    private val hashKey = "pin_hash"

    private fun derive(pin: String, salt: ByteArray): ByteArray {
        val spec = PBEKeySpec(pin.toCharArray(), salt, 250_000, 256)
        return try {
            SecretKeyFactory.getInstance("PBKDF2WithHmacSHA1")
                .generateSecret(spec).encoded
        } finally {
            spec.clearPassword()
        }
    }

    private fun verifier(keyBytes: ByteArray): ByteArray {
        val digest = MessageDigest.getInstance("SHA-256")
        digest.update("FileManagerProVaultVerifier".toByteArray())
        return digest.digest(keyBytes)
    }

    private fun encoded(bytes: ByteArray): String = Base64.encodeToString(bytes, Base64.NO_WRAP)

    fun hasPin(): Boolean = !prefs.getString(hashKey, null).isNullOrEmpty()

    @Synchronized
    fun setPin(pin: String) {
        require(pin.length >= 4) { "PIN must contain at least four digits" }
        val salt = ByteArray(16).also(random::nextBytes)
        val keyBytes = derive(pin, salt)
        prefs.edit()
            .putString(saltKey, encoded(salt))
            .putString(hashKey, encoded(verifier(keyBytes)))
            .apply()
        activeKey = SecretKeySpec(keyBytes, "AES")
    }

    private fun legacyHash(pin: String): String {
        val digest = MessageDigest.getInstance("SHA-256")
        return digest.digest(pin.toByteArray()).joinToString("") { "%02x".format(it) }
    }

    fun verifyPin(pin: String): Boolean {
        val saltText = prefs.getString(saltKey, null)
        val expectedText = prefs.getString(hashKey, null) ?: return false
        if (saltText == null) return MessageDigest.isEqual(
            legacyHash(pin).toByteArray(), expectedText.toByteArray()
        )
        return runCatching {
            val candidate = derive(pin, Base64.decode(saltText, Base64.NO_WRAP))
            MessageDigest.isEqual(verifier(candidate), Base64.decode(expectedText, Base64.NO_WRAP))
        }.getOrDefault(false)
    }

    @Synchronized
    fun unlock(pin: String): Boolean {
        val saltText = prefs.getString(saltKey, null)
        val expectedText = prefs.getString(hashKey, null) ?: return false
        // Upgrade PINs created by the previous SHA-256-only vault implementation.
        if (saltText == null) {
            if (!MessageDigest.isEqual(legacyHash(pin).toByteArray(), expectedText.toByteArray())) return false
            setPin(pin)
            migrateLegacyFiles()
            return true
        }
        val keyBytes = runCatching {
            derive(pin, Base64.decode(saltText, Base64.NO_WRAP))
        }.getOrNull() ?: return false
        if (!MessageDigest.isEqual(verifier(keyBytes), runCatching {
                Base64.decode(expectedText, Base64.NO_WRAP)
            }.getOrDefault(ByteArray(0)))) return false
        activeKey = SecretKeySpec(keyBytes, "AES")
        migrateLegacyFiles()
        return true
    }

    @Synchronized
    fun lock() {
        activeKey = null
    }

    fun listVaultFiles(): List<FileItem> =
        vaultDir.listFiles()
            ?.filterNot { it.name.endsWith(".tmp") || it.name.contains(".rekey-") || it.name.endsWith(".migrating") || it.name.endsWith(".legacy") }
            ?.map { it.toFileItem() }
            ?.sortedByDescending { it.lastModified }
            ?: emptyList()

    private fun isEncrypted(file: File): Boolean = runCatching {
        if (!file.isFile || file.length() < 16) return@runCatching false
        FileInputStream(file).use { input ->
            val header = ByteArray(4)
            input.read(header) == 4 && header.contentEquals(magic)
        }
    }.getOrDefault(false)

    private fun writeEncrypted(inputFile: File, outputFile: File, key: SecretKeySpec) {
        val iv = ByteArray(12).also(random::nextBytes)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key, GCMParameterSpec(128, iv))
        DataOutputStream(BufferedOutputStream(FileOutputStream(outputFile))).use { header ->
            header.write(magic)
            header.write(iv)
            header.flush()
        }
        CipherOutputStream(BufferedOutputStream(FileOutputStream(outputFile, true)), cipher).use { encrypted ->
            FileInputStream(inputFile).use { source -> source.copyTo(encrypted) }
        }
    }

    private fun writeEncrypted(input: java.io.InputStream, outputFile: File, key: SecretKeySpec) {
        val iv = ByteArray(12).also(random::nextBytes)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key, GCMParameterSpec(128, iv))
        DataOutputStream(BufferedOutputStream(FileOutputStream(outputFile))).use { header ->
            header.write(magic)
            header.write(iv)
            header.flush()
        }
        CipherOutputStream(BufferedOutputStream(FileOutputStream(outputFile, true)), cipher).use { encrypted ->
            input.copyTo(encrypted)
        }
    }

    private fun decryptToFile(source: File, destination: File, key: SecretKeySpec): Boolean {
        return runCatching {
            if (!isEncrypted(source)) {
                FileInputStream(source).use { plain -> FileOutputStream(destination).use { plain.copyTo(it) } }
            } else {
                DataInputStream(BufferedInputStream(FileInputStream(source))).use { input ->
                    val header = ByteArray(4)
                    input.readFully(header)
                    if (!header.contentEquals(magic)) throw SecurityException("Invalid vault file")
                    val iv = ByteArray(12)
                    input.readFully(iv)
                    val cipher = Cipher.getInstance("AES/GCM/NoPadding")
                    cipher.init(Cipher.DECRYPT_MODE, key, GCMParameterSpec(128, iv))
                    CipherInputStream(input, cipher).use { decrypted ->
                        FileOutputStream(destination).use { output -> decrypted.copyTo(output) }
                    }
                }
            }
            true
        }.getOrDefault(false)
    }

    /** Encrypt files created by earlier versions the first time the vault is unlocked. */
    private fun migrateLegacyFiles() {
        val key = activeKey ?: return
        vaultDir.listFiles()?.filter { it.isFile && !isEncrypted(it) }?.forEach { file ->
            val temp = File(vaultDir, file.name + ".migrating")
            val backup = File(vaultDir, file.name + ".legacy")
            val migrated = runCatching {
                writeEncrypted(file, temp, key)
                if (temp.length() <= 16 || !file.renameTo(backup)) {
                    temp.delete()
                    false
                } else if (temp.renameTo(file)) {
                    backup.delete()
                    true
                } else {
                    backup.renameTo(file)
                    temp.delete()
                    false
                }
            }.getOrDefault(false)
            if (!migrated) {
                temp.delete()
                if (backup.exists() && !file.exists()) backup.renameTo(file)
            }
        }
    }

    fun importFiles(paths: List<String>): Int {
        val key = activeKey ?: return 0
        var count = 0
        for (path in paths) {
            val source = File(path)
            if (!source.isFile || !source.exists()) continue
            var destination = File(vaultDir, source.name)
            var index = 1
            while (destination.exists()) {
                destination = File(vaultDir, "${source.nameWithoutExtension}_${index}.${source.extension}")
                index++
            }
            val temp = File(vaultDir, destination.name + ".tmp")
            // Keep the copy transactional and delete the source only after the encrypted file is committed.
            val written = runCatching {
                if (!temp.exists() || temp.length() <= 16) writeEncrypted(source, temp, key)
                temp.length() > 16 && temp.renameTo(destination)
            }.getOrDefault(false)
            if (written && source.delete()) count++ else temp.delete()
        }
        return count
    }

    fun importUris(context: Context, uris: List<Uri>): Int {
        val key = activeKey ?: return 0
        var count = 0
        for (uri in uris) {
            runCatching {
                var name = "file_${System.currentTimeMillis()}"
                context.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { cursor ->
                    if (cursor.moveToFirst()) {
                        val index = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                        if (index >= 0) name = File(cursor.getString(index) ?: name).name
                    }
                }
                var destination = File(vaultDir, name)
                var suffix = 1
                while (destination.exists()) {
                    destination = File(vaultDir, "${File(name).nameWithoutExtension}_${suffix}.${File(name).extension}")
                    suffix++
                }
                val temp = File(vaultDir, destination.name + ".tmp")
                val input = context.contentResolver.openInputStream(uri) ?: return@runCatching
                input.use { writeEncrypted(it, temp, key) }
                if (temp.length() > 16 && temp.renameTo(destination)) count++ else temp.delete()
            }
        }
        return count
    }

    @Synchronized
    fun changePin(oldPin: String, newPin: String): Boolean {
        if (newPin.length < 4 || !verifyPin(oldPin)) return false
        val oldKey = activeKey ?: return false
        val newSalt = ByteArray(16).also(random::nextBytes)
        val newBytes = derive(newPin, newSalt)
        val newKey = SecretKeySpec(newBytes, "AES")
        val files = vaultDir.listFiles()?.filter { it.isFile && !it.name.endsWith(".tmp") } ?: emptyList()
        val staged = mutableListOf<Triple<File, File, File>>()
        try {
            for (file in files) {
                val plain = File(vaultDir, file.name + ".rekey-plain")
                val encrypted = File(vaultDir, file.name + ".rekey-new")
                if (!decryptToFile(file, plain, oldKey)) throw IllegalStateException("Could not decrypt vault item")
                writeEncrypted(plain, encrypted, newKey)
                plain.delete()
                if (encrypted.length() <= 16) throw IllegalStateException("Could not encrypt vault item")
                staged.add(Triple(file, encrypted, File(vaultDir, file.name + ".rekey-old")))
            }
            for ((original, replacement, backup) in staged) {
                if (!original.renameTo(backup)) throw IllegalStateException("Could not stage vault item")
                if (!replacement.renameTo(original)) {
                    backup.renameTo(original)
                    throw IllegalStateException("Could not replace vault item")
                }
            }
            staged.forEach { it.third.delete() }
            prefs.edit()
                .putString(saltKey, encoded(newSalt))
                .putString(hashKey, encoded(verifier(newBytes)))
                .apply()
            activeKey = newKey
            return true
        } catch (_: Exception) {
            staged.forEach { (original, replacement, backup) ->
                if (backup.exists()) {
                    original.delete()
                    backup.renameTo(original)
                }
                replacement.delete()
            }
            vaultDir.listFiles()?.filter { it.name.contains(".rekey-") }?.forEach { it.delete() }
            return false
        }
    }

    fun restoreFile(vaultPath: String, destDir: String): Boolean {
        val key = activeKey ?: return false
        val source = File(vaultPath)
        if (!source.exists() || !source.isFile) return false
        val directory = File(destDir).apply { mkdirs() }
        var destination = File(directory, source.name)
        var suffix = 1
        while (destination.exists()) {
            destination = File(directory, "${source.nameWithoutExtension}_${suffix}.${source.extension}")
            suffix++
        }
        val decrypted = decryptToFile(source, destination, key)
        if (!decrypted) {
            destination.delete()
            return false
        }
        if (!source.delete()) {
            destination.delete()
            return false
        }
        return true
    }

    fun deleteFile(vaultPath: String): Boolean = File(vaultPath).deleteRecursively()
}
''',
    "app/src/main/java/com/example/profilemanager/ai/AiEngine.kt": r'''package com.example.profilemanager.ai
import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import java.io.File
import java.io.FileInputStream
import java.security.MessageDigest

data class DuplicateImageItem(
    val duplicate: String,
    val original: String,
    val similarity: Float
)

/**
 * On-device file index and exact duplicate detector.
 * Uses standard SQLite tables for compatibility with older Android SQLite builds.
 */
class AiEngine(private val context: Context) {
    private val db: SQLiteDatabase by lazy {
        val databaseFile = File(context.filesDir, "ai_index.db")
        SQLiteDatabase.openOrCreateDatabase(databaseFile, null).apply {
            execSQL(
                "CREATE TABLE IF NOT EXISTS files_index (" +
                    "path TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL)"
            )
            execSQL("CREATE INDEX IF NOT EXISTS idx_files_index_name ON files_index(name)")
        }
    }

    fun indexFile(path: String, name: String) {
        val values = ContentValues().apply {
            put("path", path)
            put("name", name)
        }
        db.insertWithOnConflict("files_index", null, values, SQLiteDatabase.CONFLICT_REPLACE)
    }

    fun clearIndex() {
        db.delete("files_index", null, null)
    }

    fun countIndexed(): Int = runCatching {
        db.rawQuery("SELECT COUNT(*) FROM files_index", null).use { cursor ->
            if (cursor.moveToFirst()) cursor.getInt(0) else 0
        }
    }.getOrDefault(0)

    fun search(query: String, limit: Int = 30): List<String> {
        val normalized = query.trim().lowercase()
        if (normalized.isEmpty()) return emptyList()
        val pattern = "%$normalized%"
        val prefix = "$normalized%"
        val result = mutableListOf<String>()
        runCatching {
            db.rawQuery(
                "SELECT path FROM files_index " +
                    "WHERE lower(name) LIKE ? OR lower(path) LIKE ? " +
                    "ORDER BY CASE WHEN lower(name) = ? THEN 0 " +
                    "WHEN lower(name) LIKE ? THEN 1 ELSE 2 END, name COLLATE NOCASE " +
                    "LIMIT ?",
                arrayOf(pattern, pattern, normalized, prefix, limit.coerceIn(1, 500).toString())
            ).use { cursor ->
                while (cursor.moveToNext()) result.add(cursor.getString(0))
            }
        }
        return result
    }

    private fun sha256(file: File): String? = runCatching {
        val digest = MessageDigest.getInstance("SHA-256")
        FileInputStream(file).use { input ->
            val buffer = ByteArray(64 * 1024)
            while (true) {
                val read = input.read(buffer)
                if (read < 0) break
                digest.update(buffer, 0, read)
            }
        }
        digest.digest().joinToString("") { "%02x".format(it) }
    }.getOrNull()

    /** Finds byte-for-byte identical images, not merely files with equal sizes. */
    fun findDuplicateImages(rootPath: String, max: Int): List<DuplicateImageItem> {
        if (max <= 0) return emptyList()
        val root = File(rootPath)
        val images = runCatching {
            root.walkTopDown().maxDepth(8)
                .filter { it.isFile && it.extension.lowercase() in setOf("jpg", "jpeg", "png", "webp", "gif", "bmp") }
                .take((max * 100).coerceAtMost(2_000))
                .toList()
        }.getOrDefault(emptyList())

        val hashes = mutableMapOf<String, MutableList<File>>()
        images.groupBy { it.length() }.values.filter { it.size > 1 }.flatten().forEach { file ->
            val hash = sha256(file) ?: return@forEach
            hashes.getOrPut(hash) { mutableListOf() }.add(file)
        }

        val duplicates = mutableListOf<DuplicateImageItem>()
        hashes.values.filter { it.size > 1 }.forEach { group ->
            val original = group.first()
            group.drop(1).forEach { duplicate ->
                if (duplicates.size < max) {
                    duplicates.add(DuplicateImageItem(duplicate.absolutePath, original.absolutePath, 1f))
                }
            }
        }
        return duplicates
    }
}

''',
    "app/src/main/java/com/example/profilemanager/ai/IndexingWorker.kt": r'''package com.example.profilemanager.ai

import android.content.Context
import android.os.Environment
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import com.example.profilemanager.ProFileManagerApp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

class IndexingWorker(appContext: Context, params: WorkerParameters) : CoroutineWorker(appContext, params) {
    override suspend fun doWork(): Result {
        val app = applicationContext as? ProFileManagerApp ?: return Result.success()
        return withContext(Dispatchers.IO) {
            runCatching {
                val root = Environment.getExternalStorageDirectory()
                app.aiEngine.clearIndex()
                root.walkTopDown().maxDepth(5)
                    .filter { it.isFile && !it.name.startsWith(".") }
                    .take(2_000)
                    .forEach { file -> app.aiEngine.indexFile(file.absolutePath, file.name) }
                Result.success()
            }.getOrElse { Result.retry() }
        }
    }
}
''',
    "app/src/main/java/com/example/profilemanager/ui/Components.kt": r'''package com.example.profilemanager.ui

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.Settings
import android.webkit.MimeTypeMap
import android.widget.Toast
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Android
import androidx.compose.material.icons.filled.Description
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.FolderZip
import androidx.compose.material.icons.filled.Image
import androidx.compose.material.icons.filled.InsertDriveFile
import androidx.compose.material.icons.filled.Movie
import androidx.compose.material.icons.filled.MusicNote
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import com.example.profilemanager.data.FileItem
import java.io.File

fun toast(context: Context, message: String) {
    Toast.makeText(context, message, Toast.LENGTH_SHORT).show()
}

fun hasStoragePermission(context: Context): Boolean {
    return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
        Environment.isExternalStorageManager() ||
            (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q && Environment.isExternalStorageLegacy())
    } else {
        val readGranted = ContextCompat.checkSelfPermission(context, Manifest.permission.READ_EXTERNAL_STORAGE) == PackageManager.PERMISSION_GRANTED
        val writeGranted = ContextCompat.checkSelfPermission(context, Manifest.permission.WRITE_EXTERNAL_STORAGE) == PackageManager.PERMISSION_GRANTED
        readGranted && writeGranted
    }
}

fun openFileExternally(context: Context, path: String) {
    val file = File(path)
    if (!file.exists()) {
        toast(context, "الملف غير موجود")
        return
    }
    val ext = file.extension.lowercase()
    val mime = MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext) ?: "*/*"
    runCatching {
        val uri = FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", file)
        val intent = Intent(Intent.ACTION_VIEW).apply {
            setDataAndType(uri, mime)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        context.startActivity(Intent.createChooser(intent, "فتح باستخدام"))
    }.onFailure {
        toast(context, "لا يوجد تطبيق لفتح هذا الملف")
    }
}

fun shareFile(context: Context, path: String) {
    val file = File(path)
    if (!file.exists()) {
        toast(context, "الملف غير موجود")
        return
    }
    val ext = file.extension.lowercase()
    val mime = MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext) ?: "*/*"
    runCatching {
        val uri = FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", file)
        val intent = Intent(Intent.ACTION_SEND).apply {
            type = mime
            putExtra(Intent.EXTRA_STREAM, uri)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        context.startActivity(Intent.createChooser(intent, "مشاركة"))
    }.onFailure {
        toast(context, "تعذرت المشاركة")
    }
}

@Composable
fun StoragePermissionCard(onRequest: () -> Unit) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(12.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.errorContainer)
    ) {
        Column(Modifier.padding(16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Default.Warning, contentDescription = null, tint = MaterialTheme.colorScheme.error)
                Spacer(Modifier.size(8.dp))
                Text("مطلوب صلاحية الوصول للملفات", style = MaterialTheme.typography.titleMedium)
            }
            Spacer(Modifier.height(6.dp))
            Text("لتمكين عرض وإدارة ملفات الهاتف، اضغط على الزر أدناه وامنح التطبيق الصلاحية.", style = MaterialTheme.typography.bodyMedium)
            Spacer(Modifier.height(10.dp))
            Button(onClick = onRequest) {
                Text("منح صلاحية إدارة الملفات")
            }
        }
    }
}

@Composable
fun EmptyState(text: String) {
    Column(
        Modifier.fillMaxWidth().padding(32.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center
    ) {
        Icon(
            Icons.Default.Folder,
            contentDescription = null,
            modifier = Modifier.size(48.dp),
            tint = MaterialTheme.colorScheme.outline
        )
        Spacer(Modifier.height(8.dp))
        Text(text, style = MaterialTheme.typography.bodyLarge, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
fun InputDialog(
    title: String,
    label: String,
    initialValue: String = "",
    confirmText: String = "تأكيد",
    onConfirm: (String) -> Unit,
    onDismiss: () -> Unit
) {
    var value by remember { mutableStateOf(initialValue) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(title) },
        text = {
            OutlinedTextField(
                value = value,
                onValueChange = { value = it },
                label = { Text(label) },
                singleLine = true,
                modifier = Modifier.fillMaxWidth()
            )
        },
        confirmButton = {
            TextButton(onClick = {
                if (value.isNotBlank()) onConfirm(value.trim())
            }) { Text(confirmText) }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) { Text("إلغاء") }
        }
    )
}

@Composable
fun ConfirmDialog(
    title: String,
    message: String,
    confirmText: String = "تأكيد",
    onConfirm: () -> Unit,
    onDismiss: () -> Unit
) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(title) },
        text = { Text(message) },
        confirmButton = { TextButton(onClick = onConfirm) { Text(confirmText) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("إلغاء") } }
    )
}

@Composable
fun FileItemIcon(item: FileItem) {
    val (icon, color) = when {
        item.isDirectory -> Icons.Default.Folder to Color(0xFFF9A825)
        item.extension in listOf("jpg", "jpeg", "png", "webp", "gif") -> Icons.Default.Image to Color(0xFF43A047)
        item.extension in listOf("mp4", "mkv", "mov", "avi", "3gp") -> Icons.Default.Movie to Color(0xFFE53935)
        item.extension in listOf("mp3", "wav", "ogg", "m4a", "flac") -> Icons.Default.MusicNote to Color(0xFF8E24AA)
        item.extension in listOf("zip", "rar", "7z", "tar", "gz") -> Icons.Default.FolderZip to Color(0xFFFB8C00)
        item.extension == "apk" -> Icons.Default.Android to Color(0xFF43A047)
        item.extension in listOf("txt", "md", "xml", "json", "pdf", "doc", "docx", "kt", "kts") ->
            Icons.Default.Description to Color(0xFF1E88E5)
        else -> Icons.Default.InsertDriveFile to Color(0xFF546E7A)
    }
    Icon(
        imageVector = icon,
        contentDescription = null,
        modifier = Modifier.size(28.dp),
        tint = color
    )
}
''',
    "app/src/main/java/com/example/profilemanager/ui/FilesScreen.kt": r'''@file:OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)
package com.example.profilemanager.ui

import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.Settings as AndroidSettings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.ArrowBack
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import com.example.profilemanager.ProFileManagerApp
import com.example.profilemanager.data.toFileItem
import com.example.profilemanager.ai.OfficeViewer
import com.example.profilemanager.data.FileItem
import com.example.profilemanager.data.Settings
import com.example.profilemanager.data.SortOption
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File

@Composable
fun FilesScreen(app: ProFileManagerApp) {
    val context = LocalContext.current
    val repo = app.fileEngineRepository
    val scope = rememberCoroutineScope()
    val settings by app.settingsRepository.settingsFlow.collectAsState(initial = Settings())
    val rootPath = remember { Environment.getExternalStorageDirectory().absolutePath }

    var currentPath by remember { mutableStateOf(rootPath) }
    var items by remember { mutableStateOf<List<FileItem>>(emptyList()) }
    var trashItems by remember { mutableStateOf<List<FileItem>>(emptyList()) }
    var globalResults by remember { mutableStateOf<List<FileItem>>(emptyList()) }
    var globalSearchMode by remember { mutableStateOf(false) }
    var query by remember { mutableStateOf("") }
    var selected by remember { mutableStateOf<Set<String>>(emptySet()) }
    val quickPrefs = remember { context.getSharedPreferences("quick_access", 0) }
    var favoritePaths by remember { mutableStateOf(quickPrefs.getStringSet("favorites", emptySet())?.toSet() ?: emptySet()) }
    var recentPaths by remember { mutableStateOf(quickPrefs.getStringSet("recent", emptySet())?.toList() ?: emptyList()) }
    var quickFilter by remember { mutableStateOf("all") }
    var sortOption by remember { mutableStateOf(settings.defaultSort) }
    var loading by remember { mutableStateOf(false) }
    var showTrash by remember { mutableStateOf(false) }
    var clipboardPaths by remember { mutableStateOf<List<String>>(emptyList()) }
    var clipboardIsCut by remember { mutableStateOf(false) }
    var showCreateFolder by remember { mutableStateOf(false) }
    var showCreateFile by remember { mutableStateOf(false) }
    var renameTarget by remember { mutableStateOf<FileItem?>(null) }
    var detailsTarget by remember { mutableStateOf<FileItem?>(null) }
    var previewContent by remember { mutableStateOf<Pair<String, String>?>(null) }
    var confirmPermanentDelete by remember { mutableStateOf(false) }
    var statusMsg by remember { mutableStateOf("جاهز") }

    var permissionGranted by remember { mutableStateOf(hasStoragePermission(context)) }

    val settingsPermissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) {
        permissionGranted = hasStoragePermission(context)
    }

    val runtimePermissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) {
        permissionGranted = hasStoragePermission(context)
    }

    fun requestStoragePermission() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val appSettingsIntent = Intent(AndroidSettings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION).apply {
                data = Uri.parse("package:${context.packageName}")
            }
            val fallbackIntent = Intent(AndroidSettings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION)
            runCatching {
                settingsPermissionLauncher.launch(appSettingsIntent)
            }.onFailure {
                runCatching { settingsPermissionLauncher.launch(fallbackIntent) }
                    .onFailure { permissionGranted = hasStoragePermission(context) }
            }
        } else {
            runtimePermissionLauncher.launch(
                arrayOf(
                    android.Manifest.permission.READ_EXTERNAL_STORAGE,
                    android.Manifest.permission.WRITE_EXTERNAL_STORAGE
                )
            )
        }
    }

    suspend fun refresh() {
        loading = true
        trashItems = repo.listTrash()
        items = if (showTrash) emptyList() else repo.listDirectory(currentPath, settings.showHiddenFiles, sortOption)
        loading = false
    }

    LaunchedEffect(currentPath, settings.showHiddenFiles, sortOption, showTrash) {
        refresh()
    }

    LaunchedEffect(permissionGranted) {
        if (permissionGranted) refresh()
    }

    val displayList = when {
        showTrash -> if (query.isBlank()) trashItems else trashItems.filter { it.name.contains(query, true) }
        globalSearchMode -> globalResults
        quickFilter == "favorites" -> favoritePaths.mapNotNull { path -> File(path).takeIf { it.exists() }?.toFileItem() }
        quickFilter == "recent" -> recentPaths.mapNotNull { path -> File(path).takeIf { it.exists() }?.toFileItem() }
        query.isBlank() -> items
        else -> items.filter { it.name.contains(query, true) }
    }

    Column(Modifier.fillMaxSize().padding(12.dp)) {
        if (!permissionGranted) {
            StoragePermissionCard(onRequest = { requestStoragePermission() })
            Spacer(Modifier.height(8.dp))
        }

        Card(Modifier.fillMaxWidth(), shape = RoundedCornerShape(16.dp)) {
            Column(Modifier.padding(12.dp)) {
                Row(
                    Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween
                ) {
                    Text(
                        if (showTrash) "سلة المهملات" else "مدير الملفات",
                        style = MaterialTheme.typography.titleLarge
                    )
                    Row {
                        if (showTrash) {
                            TextButton(onClick = { showTrash = false }) { Text("رجوع للملفات") }
                        } else {
                            IconButton(onClick = { currentPath = rootPath; globalSearchMode = false }) {
                                Icon(Icons.Default.Home, contentDescription = "الرئيسية")
                            }
                            IconButton(onClick = { scope.launch { refresh() } }) {
                                Icon(Icons.Default.Refresh, contentDescription = "تحديث")
                            }
                        }
                    }
                }
                if (!showTrash) {
                    Text(
                        "المسار: $currentPath",
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
                Spacer(Modifier.height(4.dp))
                Text(statusMsg, style = MaterialTheme.typography.bodyMedium)
            }
        }

        Spacer(Modifier.height(8.dp))

        if (!showTrash) {
            OutlinedTextField(
                value = query,
                onValueChange = { query = it; if (it.isBlank()) globalSearchMode = false },
                leadingIcon = { Icon(Icons.Default.Search, contentDescription = null) },
                label = { Text("بحث سريع") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(12.dp)
            )
            Spacer(Modifier.height(6.dp))

            Row(
                Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                FilterChip(selected = quickFilter == "all", onClick = { quickFilter = "all" }, label = { Text("الكل") })
                FilterChip(selected = quickFilter == "favorites", onClick = { quickFilter = "favorites"; globalSearchMode = false; showTrash = false }, label = { Text("المفضلة ${favoritePaths.size}") })
                FilterChip(selected = quickFilter == "recent", onClick = { quickFilter = "recent"; globalSearchMode = false; showTrash = false }, label = { Text("الأخيرة ${recentPaths.size}") })
            }
            Row(
                Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                val parent = repo.parentPath(currentPath)
                if (parent != null && currentPath != rootPath) {
                    OutlinedButton(onClick = { currentPath = parent; globalSearchMode = false }) {
                        Icon(Icons.Default.ArrowBack, contentDescription = null)
                        Text(" للأعلى")
                    }
                }
                OutlinedButton(onClick = { showTrash = true }) {
                    Text("السلة (${trashItems.size})")
                }
                OutlinedButton(onClick = { showCreateFolder = true }) {
                    Icon(Icons.Default.Add, contentDescription = null)
                    Text(" مجلد")
                }
                OutlinedButton(onClick = { showCreateFile = true }) { Text("ملف نصي") }
                if (query.isNotBlank()) {
                    OutlinedButton(onClick = {
                        scope.launch {
                            globalResults = repo.searchLocal(rootPath, query, settings.showHiddenFiles, 100)
                            globalSearchMode = true
                            statusMsg = "نتائج البحث الشامل: ${globalResults.size}"
                        }
                    }) { Text("بحث شامل") }
                }
            }
            Spacer(Modifier.height(6.dp))
            Row(
                Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                SortOption.entries.forEach { opt ->
                    FilterChip(
                        selected = sortOption == opt,
                        onClick = { sortOption = opt },
                        label = { Text(opt.label) }
                    )
                }
            }
            Spacer(Modifier.height(6.dp))

            if (clipboardPaths.isNotEmpty() || selected.isNotEmpty()) {
                Row(
                    Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    if (clipboardPaths.isNotEmpty()) {
                        Button(onClick = {
                            scope.launch {
                                val count = if (clipboardIsCut) repo.movePaths(clipboardPaths, currentPath)
                                else repo.copyPaths(clipboardPaths, currentPath)
                                statusMsg = "تم لصق $count عنصر"
                                clipboardPaths = emptyList()
                                refresh()
                            }
                        }) { Text(if (clipboardIsCut) "نقل هنا" else "لصق هنا") }
                    }
                    if (selected.isNotEmpty()) {
                        if (selected.size == 1) {
                            val onlyPath = selected.first()
                            val onlyItem = items.find { it.path == onlyPath }
                            if (onlyItem != null && !onlyItem.isDirectory) {
                                OutlinedButton(onClick = { openFileExternally(context, onlyItem.path) }) { Text("فتح") }
                                OutlinedButton(onClick = { shareFile(context, onlyItem.path) }) { Text("مشاركة") }
                            }
                        }
                        OutlinedButton(onClick = {
                            clipboardPaths = selected.toList()
                            clipboardIsCut = false
                            statusMsg = "تم نسخ ${selected.size} عنصر"
                        }) { Text("نسخ") }
                        OutlinedButton(onClick = {
                            clipboardPaths = selected.toList()
                            clipboardIsCut = true
                            statusMsg = "تم قص ${selected.size} عنصر"
                        }) { Text("قص") }
                        Button(onClick = {
                            scope.launch {
                                repo.moveToTrash(selected.toList(), settings.trashRetentionDays)
                                statusMsg = "تم نقل ${selected.size} إلى السلة"
                                selected = emptySet()
                                refresh()
                            }
                        }) { Text("للسلة") }

                        OutlinedButton(onClick = {
                            scope.launch {
                                val zipOut = File(currentPath, "archive_${System.currentTimeMillis()}.zip")
                                val ok = withContext(Dispatchers.IO) {
                                    app.archiveManager.createZip(selected.map { File(it) }, zipOut)
                                }
                                statusMsg = if (ok) "تم إنشاء ${zipOut.name}" else "فشل الضغط"
                                selected = emptySet()
                                refresh()
                            }
                        }) { Text("ضغط ZIP") }
                        if (selected.size == 1) {
                            val item = items.find { it.path == selected.first() }
                            if (item != null) {
                                OutlinedButton(onClick = { renameTarget = item }) { Text("تسمية") }
                            }
                        }
                        OutlinedButton(onClick = { confirmPermanentDelete = true }) { Text("حذف نهائي") }
                        OutlinedButton(onClick = { selected = emptySet() }) { Text("إلغاء (${selected.size})") }
                    }
                }
            }
        } else {
            Row(
                Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Button(onClick = {
                    scope.launch {
                        val paths = selected.ifEmpty { trashItems.map { it.path }.toSet() }
                        val res = repo.restoreFromTrash(paths.toList(), rootPath)
                        statusMsg = "تم استعادة ${res.getOrDefault(0)} عنصر"
                        selected = emptySet()
                        refresh()
                    }
                }) { Text("استعادة") }
                OutlinedButton(onClick = {
                    scope.launch {
                        repo.emptyTrash()
                        statusMsg = "تم تفريغ السلة"
                        selected = emptySet()
                        refresh()
                    }
                }) { Text("تفريغ السلة") }
            }
        }

        Spacer(Modifier.height(8.dp))

        if (loading) {
            Text("جارٍ التحميل...", style = MaterialTheme.typography.bodyMedium)
            Spacer(Modifier.height(8.dp))
        }

        if (displayList.isEmpty()) {
            EmptyState(if (showTrash) "السلة فارغة" else "لا توجد ملفات")
        } else {
            LazyColumn(
                modifier = Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                items(displayList, key = { it.path }) { item ->
                    val isSelected = item.path in selected
                    Card(
                        onClick = {
                            if (!showTrash && item.isDirectory && selected.isEmpty() && !globalSearchMode) {
                                currentPath = item.path
                            } else {
                                selected = if (isSelected) selected - item.path else selected + item.path
                            }
                        },
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(12.dp)
                    ) {
                        Row(
                            Modifier.fillMaxWidth().padding(12.dp),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            FileItemIcon(item)
                            Spacer(Modifier.size(12.dp))
                            Column(Modifier.weight(1f)) {
                                Text(item.name, style = MaterialTheme.typography.titleMedium)
                                Text(
                                    "${item.formattedSize} • ${item.formattedDate}",
                                    style = MaterialTheme.typography.bodyMedium,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant
                                )
                            }
                            if (isSelected) {
                                Text("✓", style = MaterialTheme.typography.titleLarge, color = MaterialTheme.colorScheme.primary)
                            }
                        }
                    }
                    if (isSelected && !showTrash && !item.isDirectory && !globalSearchMode) {
                        Row(
                            Modifier.fillMaxWidth().padding(horizontal = 8.dp).horizontalScroll(rememberScrollState()),
                            horizontalArrangement = Arrangement.spacedBy(6.dp)
                        ) {
                            TextButton(onClick = { detailsTarget = item }) { Text("تفاصيل") }
                            TextButton(onClick = {
                                recentPaths = (listOf(item.path) + recentPaths.filterNot { it == item.path }).take(100)
                                quickPrefs.edit().putStringSet("recent", recentPaths.toSet()).apply()
                                openFileExternally(context, item.path)
                            }) { Text("فتح") }
                            TextButton(onClick = {
                                favoritePaths = if (item.path in favoritePaths) favoritePaths - item.path else favoritePaths + item.path
                                quickPrefs.edit().putStringSet("favorites", favoritePaths).apply()
                            }) { Text(if (item.path in favoritePaths) "إزالة من المفضلة" else "إضافة للمفضلة") }
                            TextButton(onClick = {
                                scope.launch {
                                    if (item.extension == "zip") {
                                        val dest = File(currentPath, item.name.removeSuffix(".zip"))
                                        val n = withContext(Dispatchers.IO) {
                                            app.archiveManager.extractZip(File(item.path), dest)
                                        }
                                        statusMsg = "تم فك الضغط: $n ملف"
                                        refresh()
                                    } else if (item.extension in listOf("txt", "xml", "json", "kt", "md")) {
                                        val text = withContext(Dispatchers.IO) {
                                            runCatching { File(item.path).readText().take(15000) }.getOrDefault("تعذرت القراءة")
                                        }
                                        val shown = if (item.extension == "xml") OfficeViewer.previewXml(text) else text
                                        previewContent = item.name to shown
                                    } else {
                                        statusMsg = "المعاينة متاحة لملفات النص و XML و ZIP"
                                    }
                                }
                            }) { Text("معاينة/فك") }
                        }
                    }
                }
            }
        }
    }

    if (showCreateFolder) {
        InputDialog(
            title = "مجلد جديد",
            label = "اسم المجلد",
            confirmText = "إنشاء",
            onConfirm = { name ->
                scope.launch {
                    repo.createFolder(currentPath, name)
                    statusMsg = "تم إنشاء المجلد $name"
                    showCreateFolder = false
                    refresh()
                }
            },
            onDismiss = { showCreateFolder = false }
        )
    }

    if (showCreateFile) {
        InputDialog(
            title = "ملف نصي جديد",
            label = "اسم الملف (مثل notes.txt)",
            confirmText = "إنشاء",
            onConfirm = { name ->
                scope.launch {
                    repo.createTextFile(currentPath, name, "ملف جديد من File Manager Pro\n")
                    statusMsg = "تم إنشاء الملف $name"
                    showCreateFile = false
                    refresh()
                }
            },
            onDismiss = { showCreateFile = false }
        )
    }

    renameTarget?.let { target ->
        InputDialog(
            title = "إعادة تسمية",
            label = "الاسم الجديد",
            initialValue = target.name,
            confirmText = "حفظ",
            onConfirm = { newName ->
                scope.launch {
                    repo.rename(target.path, newName)
                    statusMsg = "تمت إعادة التسمية إلى $newName"
                    renameTarget = null
                    selected = emptySet()
                    refresh()
                }
            },
            onDismiss = { renameTarget = null }
        )
    }

    detailsTarget?.let { item ->
        AlertDialog(
            onDismissRequest = { detailsTarget = null },
            title = { Text("تفاصيل الملف") },
            text = {
                Column {
                    Text("الاسم: ${item.name}")
                    Text("المسار: ${item.path}")
                    Text("الحجم: ${item.formattedSize}")
                    Text("التاريخ: ${item.formattedDate}")
                    Text("النوع: ${if (item.isDirectory) "مجلد" else item.extension.ifEmpty { "ملف" }}")
                }
            },
            confirmButton = { TextButton(onClick = { detailsTarget = null }) { Text("إغلاق") } }
        )
    }

    previewContent?.let { (name, content) ->
        AlertDialog(
            onDismissRequest = { previewContent = null },
            title = { Text("معاينة: $name") },
            text = { Column { Text(content.take(4000), style = MaterialTheme.typography.bodyMedium) } },
            confirmButton = { TextButton(onClick = { previewContent = null }) { Text("إغلاق") } }
        )
    }

    if (confirmPermanentDelete) {
        ConfirmDialog(
            title = "حذف نهائي",
            message = "سيتم حذف ${selected.size} عنصر نهائيًا دون إمكانية الاسترجاع. هل أنت متأكد؟",
            confirmText = "احذف نهائيًا",
            onConfirm = {
                confirmPermanentDelete = false
                scope.launch {
                    val paths = selected.toList()
                    val r = repo.deleteDirectlyPermanently(paths)
                    if (r.isSuccess) {
                        statusMsg = "تم الحذف النهائي: ${r.getOrDefault(0)}"
                        selected = emptySet()
                        refresh()
                    } else statusMsg = "فشل الحذف"
                }
            },
            onDismiss = { confirmPermanentDelete = false }
        )
    }
}
''',
    "app/src/main/java/com/example/profilemanager/ui/StorageAnalysisScreen.kt": r'''@file:OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)
package com.example.profilemanager.ui

import android.os.Environment
import android.os.StatFs
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.example.profilemanager.ProFileManagerApp
import com.example.profilemanager.ai.DuplicateImageItem
import com.example.profilemanager.data.FileItem
import com.example.profilemanager.data.formatBytes
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

enum class ScanType { QUICK, DEEP }

@Composable
fun StorageAnalysisScreen(app: ProFileManagerApp) {
    val repo = app.fileEngineRepository
    val scope = rememberCoroutineScope()
    val rootPath = remember { Environment.getExternalStorageDirectory().absolutePath }

    var results by remember { mutableStateOf<List<FileItem>>(emptyList()) }
    var duplicates by remember { mutableStateOf<List<DuplicateImageItem>>(emptyList()) }
    var selected by remember { mutableStateOf<Set<String>>(emptySet()) }
    var scanning by remember { mutableStateOf(false) }
    var status by remember { mutableStateOf("جاهز لتحليل التخزين") }
    var confirmDelete by remember { mutableStateOf(false) }

    val stat = remember { StatFs(rootPath) }
    val total = remember { stat.totalBytes }
    val free = remember { stat.availableBytes }
    val used = (total - free).coerceAtLeast(0L)
    val fraction = if (total > 0) used.toFloat() / total else 0f

    fun scan(type: ScanType) {
        scanning = true
        scope.launch {
            val junk = repo.findJunkAndLarge(rootPath, 200).toMutableList()
            if (type == ScanType.DEEP) {
                junk.addAll(repo.findEmptyFolders(rootPath))
                duplicates = withContext(Dispatchers.IO) { app.aiEngine.findDuplicateImages(rootPath, 5) }
            } else {
                duplicates = emptyList()
            }
            results = junk.distinctBy { it.path }
            selected = emptySet()
            val totalJunk = results.sumOf { it.sizeBytes }
            status = "تم الفحص: ${results.size} عنصر • الحجم: ${formatBytes(totalJunk)}"
            scanning = false
        }
    }

    Column(Modifier.fillMaxSize().padding(12.dp)) {
        Card(Modifier.fillMaxWidth(), shape = RoundedCornerShape(16.dp)) {
            Column(Modifier.padding(16.dp)) {
                Text("مساحة التخزين", style = MaterialTheme.typography.titleLarge)
                Spacer(Modifier.height(6.dp))
                LinearProgressIndicator(
                    progress = { fraction },
                    modifier = Modifier.fillMaxWidth().height(8.dp),
                    color = MaterialTheme.colorScheme.primary
                )
                Spacer(Modifier.height(6.dp))
                Text("المستخدم: ${formatBytes(used)} • المتاح: ${formatBytes(free)} • الإجمالي: ${formatBytes(total)}", style = MaterialTheme.typography.bodyMedium)
            }
        }
        Spacer(Modifier.height(10.dp))

        Card(Modifier.fillMaxWidth(), shape = RoundedCornerShape(16.dp)) {
            Column(Modifier.padding(16.dp)) {
                Text("تحليل التخزين الذكي", style = MaterialTheme.typography.headlineMedium)
                Spacer(Modifier.height(4.dp))
                Text(status, style = MaterialTheme.typography.bodyMedium)
                Spacer(Modifier.height(10.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = { scan(ScanType.QUICK) }, enabled = !scanning) { Text("فحص سريع") }
                    Button(onClick = { scan(ScanType.DEEP) }, enabled = !scanning) { Text("فحص عميق") }
                }
            }
        }
        Spacer(Modifier.height(10.dp))

        if (results.isNotEmpty()) {
            Row(
                Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Button(onClick = { confirmDelete = true }) { Text("حذف نهائي (${selected.size})") }
                OutlinedButton(onClick = {
                    selected = if (selected.size == results.size) emptySet() else results.map { it.path }.toSet()
                }) { Text(if (selected.size == results.size) "إلغاء الكل" else "تحديد الكل") }
            }
            Spacer(Modifier.height(8.dp))
        }

        if (duplicates.isNotEmpty()) {
            Card(Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp)) {
                Column(Modifier.padding(12.dp)) {
                    Text("الصور المتطابقة: ${duplicates.size}", style = MaterialTheme.typography.titleMedium)
                    duplicates.forEach { d ->
                        Text("${d.duplicate} ← نسخة مطابقة لـ ${d.original}", style = MaterialTheme.typography.bodyMedium)
                    }
                }
            }
            Spacer(Modifier.height(8.dp))
        }

        if (results.isEmpty() && !scanning) {
            EmptyState("اضغط على فحص سريع أو عميق لبدء التحليل")
        } else {
            LazyColumn(
                modifier = Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                items(results, key = { it.path }) { item ->
                    val isSelected = item.path in selected
                    Card(
                        onClick = { selected = if (isSelected) selected - item.path else selected + item.path },
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(12.dp)
                    ) {
                        Row(
                            Modifier.fillMaxWidth().padding(12.dp),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            FileItemIcon(item)
                            Spacer(Modifier.size(10.dp))
                            Column(Modifier.weight(1f)) {
                                Text(item.name, style = MaterialTheme.typography.titleMedium)
                                Text(
                                    "${item.formattedSize} • ${item.path}",
                                    style = MaterialTheme.typography.bodyMedium,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant
                                )
                            }
                            if (isSelected) {
                                Text("✓", style = MaterialTheme.typography.titleLarge, color = MaterialTheme.colorScheme.primary)
                            }
                        }
                    }
                }
            }
        }
    }

    if (confirmDelete) {
        ConfirmDialog(
            title = "حذف نهائي",
            message = "سيتم حذف ${selected.size} عنصر نهائيًا. هل أنت متأكد؟",
            confirmText = "احذف",
            onConfirm = {
                confirmDelete = false
                scope.launch {
                    val paths = selected.toList()
                    val r = repo.deleteDirectlyPermanently(paths)
                    if (r.isSuccess) {
                        results = results.filter { it.path !in paths }
                        status = "تم حذف ${paths.size} نهائيًا"
                        selected = emptySet()
                    } else status = "فشل الحذف"
                }
            },
            onDismiss = { confirmDelete = false }
        )
    }
}
''',
    "app/src/main/java/com/example/profilemanager/ui/VaultScreen.kt": r'''@file:OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)
package com.example.profilemanager.ui

import android.os.Environment
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import com.example.profilemanager.ProFileManagerApp
import com.example.profilemanager.data.FileItem
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

@Composable
fun VaultScreen(app: ProFileManagerApp) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val vault = app.vaultManager
    var hasPin by remember { mutableStateOf(vault.hasPin()) }
    var unlocked by remember { mutableStateOf(false) }
    var pinInput by remember { mutableStateOf("") }
    var confirmPinInput by remember { mutableStateOf("") }
    var pinError by remember { mutableStateOf("") }
    var vaultItems by remember { mutableStateOf<List<FileItem>>(emptyList()) }
    var status by remember { mutableStateOf("") }
    var showChangePin by remember { mutableStateOf(false) }
    var oldPin by remember { mutableStateOf("") }
    var newPin by remember { mutableStateOf("") }

    DisposableEffect(vault) {
        onDispose { vault.lock() }
    }

    val importLauncher = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris ->
        if (uris.isNotEmpty()) {
            scope.launch {
                val count = withContext(Dispatchers.IO) { vault.importUris(context, uris) }
                status = "تم استيراد $count ملف إلى الخزنة"
                vaultItems = withContext(Dispatchers.IO) { vault.listVaultFiles() }
            }
        }
    }

    suspend fun refreshVault() {
        vaultItems = vault.listVaultFiles()
    }

    LaunchedEffect(unlocked) {
        if (unlocked) refreshVault()
    }

    Column(Modifier.fillMaxSize().padding(12.dp)) {
        Card(Modifier.fillMaxWidth(), shape = RoundedCornerShape(16.dp)) {
            Column(Modifier.padding(16.dp)) {
                Text("الخزنة الآمنة", style = MaterialTheme.typography.headlineMedium)
                Text("ملفاتك الخاصة محمية برمز PIN", style = MaterialTheme.typography.bodyMedium)
                Spacer(Modifier.height(6.dp))
                Text(status, style = MaterialTheme.typography.bodyMedium)
            }
        }
        Spacer(Modifier.height(10.dp))

        if (!hasPin) {
            Card(Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp)) {
                Column(Modifier.padding(16.dp)) {
                    Text("إنشاء رمز PIN لأول مرة", style = MaterialTheme.typography.titleMedium)
                    Spacer(Modifier.height(8.dp))
                    OutlinedTextField(
                        value = pinInput,
                        onValueChange = { pinInput = it.filter { ch -> ch.isDigit() } },
                        label = { Text("رمز PIN (4 أرقام على الأقل)") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth()
                    )
                    Spacer(Modifier.height(8.dp))
                    OutlinedTextField(
                        value = confirmPinInput,
                        onValueChange = { confirmPinInput = it.filter { ch -> ch.isDigit() } },
                        label = { Text("تأكيد رمز PIN") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth()
                    )
                    if (pinError.isNotEmpty()) {
                        Spacer(Modifier.height(6.dp))
                        Text(pinError, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodyMedium)
                    }
                    Spacer(Modifier.height(10.dp))
                    Button(onClick = {
                        when {
                            pinInput.length < 4 -> pinError = "الرمز يجب أن يكون 4 أرقام على الأقل"
                            pinInput != confirmPinInput -> pinError = "الرمزان غير متطابقين"
                            else -> {
                                val newPinValue = pinInput
                                scope.launch {
                                    withContext(Dispatchers.IO) { vault.setPin(newPinValue) }
                                    hasPin = true
                                    unlocked = true
                                    pinInput = ""
                                    confirmPinInput = ""
                                    pinError = ""
                                    status = "تم إنشاء الخزنة وفتحها"
                                }
                            }
                        }
                    }) { Text("إنشاء وفتح") }
                }
            }
        } else if (!unlocked) {
            Card(Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp)) {
                Column(Modifier.padding(16.dp)) {
                    Text("فتح الخزنة", style = MaterialTheme.typography.titleMedium)
                    Spacer(Modifier.height(8.dp))
                    OutlinedTextField(
                        value = pinInput,
                        onValueChange = { pinInput = it.filter { ch -> ch.isDigit() } },
                        label = { Text("أدخل رمز PIN") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth()
                    )
                    if (pinError.isNotEmpty()) {
                        Spacer(Modifier.height(6.dp))
                        Text(pinError, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodyMedium)
                    }
                    Spacer(Modifier.height(10.dp))
                    Button(onClick = {
                        val enteredPin = pinInput
                        scope.launch {
                            val valid = withContext(Dispatchers.IO) { vault.unlock(enteredPin) }
                            if (valid) {
                                unlocked = true
                                pinInput = ""
                                pinError = ""
                                status = "تم فتح الخزنة"
                            } else pinError = "رمز PIN غير صحيح"
                        }
                    }) { Text("فتح") }
                }
            }
        } else {
            Row(
                Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Button(onClick = { importLauncher.launch(arrayOf("*/*")) }) { Text("استيراد ملفات") }
                OutlinedButton(onClick = { showChangePin = true }) { Text("تغيير PIN") }
                OutlinedButton(onClick = {
                    scope.launch {
                        val restored = withContext(Dispatchers.IO) {
                            vaultItems.count { vault.restoreFile(it.path, Environment.getExternalStorageDirectory().absolutePath) }
                        }
                        status = "تم استعادة $restored ملف"
                        refreshVault()
                    }
                }) { Text("استعادة الكل") }
                OutlinedButton(onClick = { vault.lock(); unlocked = false; status = "تم قفل الخزنة" }) { Text("قفل") }
            }
            Spacer(Modifier.height(8.dp))
            if (vaultItems.isEmpty()) {
                EmptyState("الخزنة فارغة — استخدم زر استيراد ملفات أو انقل ملفات من شاشة الملفات")
            } else {
                LazyColumn(
                    modifier = Modifier.weight(1f),
                    verticalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    items(vaultItems, key = { it.path }) { item ->
                        Card(Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp)) {
                            Row(
                                Modifier.fillMaxWidth().padding(12.dp),
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                FileItemIcon(item)
                                Spacer(Modifier.size(10.dp))
                                Column(Modifier.weight(1f)) {
                                    Text(item.name, style = MaterialTheme.typography.titleMedium)
                                    Text(item.formattedSize, style = MaterialTheme.typography.bodyMedium)
                                }
                                TextButton(onClick = {
                                    scope.launch {
                                        val restored = withContext(Dispatchers.IO) {
                                            vault.restoreFile(item.path, Environment.getExternalStorageDirectory().absolutePath)
                                        }
                                        status = if (restored) "تم استعادة ${item.name}" else "فشل الاستعادة"
                                        refreshVault()
                                    }
                                }) { Text("استعادة") }
                                TextButton(onClick = {
                                    scope.launch {
                                        val deleted = withContext(Dispatchers.IO) { vault.deleteFile(item.path) }
                                        status = if (deleted) "تم حذف ${item.name} نهائيًا" else "تعذر حذف الملف"
                                        refreshVault()
                                    }
                                }) { Text("حذف") }
                            }
                        }
                    }
                }
            }
        }
    }

    if (showChangePin) {
        AlertDialog(
            onDismissRequest = { showChangePin = false },
            title = { Text("تغيير رمز PIN") },
            text = {
                Column {
                    OutlinedTextField(
                        value = oldPin,
                        onValueChange = { oldPin = it.filter { ch -> ch.isDigit() } },
                        label = { Text("الرمز الحالي") },
                        singleLine = true
                    )
                    Spacer(Modifier.height(8.dp))
                    OutlinedTextField(
                        value = newPin,
                        onValueChange = { newPin = it.filter { ch -> ch.isDigit() } },
                        label = { Text("الرمز الجديد") },
                        singleLine = true
                    )
                }
            },
            confirmButton = {
                TextButton(onClick = {
                    when {
                        newPin.length < 4 -> status = "الرمز الجديد قصير جداً"
                        else -> scope.launch {
                            val changed = withContext(Dispatchers.IO) { vault.changePin(oldPin, newPin) }
                            if (changed) {
                                status = "تم تغيير رمز PIN بنجاح"
                                showChangePin = false
                                oldPin = ""
                                newPin = ""
                            } else status = "تعذر تغيير الرمز؛ لم يتم تعديل ملفات الخزنة"
                        }
                    }
                }) { Text("حفظ") }
            },
            dismissButton = { TextButton(onClick = { showChangePin = false }) { Text("إلغاء") } }
        )
    }
}
''',
    "app/src/main/java/com/example/profilemanager/ui/AiToolsScreen.kt": r'''@file:OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)
package com.example.profilemanager.ui

import android.graphics.BitmapFactory
import android.os.Environment
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import com.example.profilemanager.ProFileManagerApp
import com.example.profilemanager.ai.IndexingWorker
import com.example.profilemanager.data.FileItem
import com.example.profilemanager.data.toFileItem
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File

@Composable
fun AiToolsScreen(app: ProFileManagerApp) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var query by remember { mutableStateOf("") }
    var status by remember { mutableStateOf("جاهز للبحث الذكي والترجمة واستخراج النص") }
    var results by remember { mutableStateOf<List<FileItem>>(emptyList()) }
    var translateInput by remember { mutableStateOf("") }
    var translateOutput by remember { mutableStateOf("") }
    var ocrOutput by remember { mutableStateOf("") }
    var indexedCount by remember { mutableStateOf(app.aiEngine.countIndexed()) }

    val imagePicker = rememberLauncherForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        if (uri != null) {
            scope.launch {
                val bmp = withContext(Dispatchers.IO) {
                    runCatching { context.contentResolver.openInputStream(uri)?.use { BitmapFactory.decodeStream(it) } }.getOrNull()
                }
                if (bmp != null) {
                    ocrOutput = app.ocrManager.extractText(bmp)
                    status = "تم استخراج النص من الصورة"
                } else ocrOutput = "تعذر فتح الصورة"
            }
        }
    }

    LazyColumn(
        modifier = Modifier.fillMaxSize().padding(12.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)
    ) {
        item {
            Card(Modifier.fillMaxWidth(), shape = RoundedCornerShape(16.dp)) {
                Column(Modifier.padding(16.dp)) {
                    Text("أدوات الملفات الذكية", style = MaterialTheme.typography.headlineMedium)
                    Spacer(Modifier.height(4.dp))
                    Text(status, style = MaterialTheme.typography.bodyMedium)
                    Text("الملفات المفهرسة حالياً: $indexedCount", style = MaterialTheme.typography.bodyMedium)
                }
            }
        }

        item {
            OutlinedButton(onClick = {
                WorkManager.getInstance(context).enqueue(OneTimeWorkRequestBuilder<IndexingWorker>().build())
                status = "بدأت الفهرسة في الخلفية، انتظر قليلاً ثم ابحث"
                indexedCount = app.aiEngine.countIndexed()
            }, modifier = Modifier.fillMaxWidth()) {
                Text("فهرسة الملفات للبحث السريع")
            }
        }

        item {
            Card(Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp)) {
                Column(Modifier.padding(12.dp)) {
                    OutlinedTextField(
                        value = query,
                        onValueChange = { query = it },
                        label = { Text("ابحث باسم الملف أو جزء من المسار") },
                        modifier = Modifier.fillMaxWidth()
                    )
                    Spacer(Modifier.height(8.dp))
                    Button(onClick = {
                        scope.launch {
                            val root = Environment.getExternalStorageDirectory().absolutePath
                            val indexedItems = withContext(Dispatchers.IO) {
                                app.aiEngine.search(query, 30).mapNotNull { path ->
                                    val file = File(path)
                                    if (file.exists()) file.toFileItem() else null
                                }
                            }
                            val localItems = app.fileEngineRepository.searchLocal(root, query, false, 50)
                            results = (indexedItems + localItems).distinctBy { it.path }.take(30)
                            indexedCount = withContext(Dispatchers.IO) { app.aiEngine.countIndexed() }
                            status = "نتائج البحث: ${results.size} • الملفات المفهرسة: $indexedCount"
                        }
                    }, modifier = Modifier.fillMaxWidth()) { Text("بحث الآن") }
                }
            }
        }

        item {
            Card(Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp)) {
                Column(Modifier.padding(12.dp)) {
                    Text("الترجمة الفورية (ML Kit)", style = MaterialTheme.typography.titleMedium)
                    Spacer(Modifier.height(6.dp))
                    OutlinedTextField(
                        value = translateInput,
                        onValueChange = { translateInput = it },
                        label = { Text("نص للترجمة") },
                        modifier = Modifier.fillMaxWidth()
                    )
                    Spacer(Modifier.height(6.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(onClick = {
                            scope.launch { translateOutput = app.translationManager.translate(translateInput, true).first }
                        }) { Text("من الإنجليزية إلى العربية") }
                        OutlinedButton(onClick = {
                            scope.launch { translateOutput = app.translationManager.translate(translateInput, false).first }
                        }) { Text("من العربية إلى الإنجليزية") }
                    }
                    if (translateOutput.isNotBlank()) {
                        Spacer(Modifier.height(6.dp))
                        Text("الترجمة: $translateOutput", style = MaterialTheme.typography.bodyLarge)
                    }
                }
            }
        }

        item {
            Card(Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp)) {
                Column(Modifier.padding(12.dp)) {
                    Text("استخراج النص من الصور (OCR)", style = MaterialTheme.typography.titleMedium)
                    Text("التعرّف الحالي يدعم النصوص اللاتينية.", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Spacer(Modifier.height(6.dp))
                    Button(onClick = { imagePicker.launch("image/*") }) {
                        Text("اختر صورة لاستخراج النص")
                    }
                    if (ocrOutput.isNotBlank()) {
                        Spacer(Modifier.height(6.dp))
                        Text(ocrOutput.take(1000), style = MaterialTheme.typography.bodyMedium)
                    }
                }
            }
        }

        items(results, key = { it.path }) { item ->
            Card(Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp)) {
                Row(Modifier.padding(12.dp)) {
                    FileItemIcon(item)
                    Spacer(Modifier.height(8.dp))
                    Column(Modifier.padding(start = 10.dp)) {
                        Text(item.name, style = MaterialTheme.typography.titleMedium)
                        Text(item.path, style = MaterialTheme.typography.bodyMedium)
                    }
                }
            }
        }
    }
}
''',
    "app/src/main/java/com/example/profilemanager/MainActivity.kt": r'''@file:OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)
package com.example.profilemanager

import android.app.Application
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Build
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.unit.LayoutDirection
import com.example.profilemanager.ai.AiEngine
import com.example.profilemanager.ai.OcrManager
import com.example.profilemanager.ai.TranslationManager
import com.example.profilemanager.data.ArchiveManager
import com.example.profilemanager.data.FileEngineRepository
import com.example.profilemanager.data.Settings
import com.example.profilemanager.data.SettingsRepository
import com.example.profilemanager.data.ThemePreference
import com.example.profilemanager.data.VaultManager
import com.example.profilemanager.ui.AiToolsScreen
import com.example.profilemanager.ui.FilesScreen
import com.example.profilemanager.ui.ExternalStorageScreen
import com.example.profilemanager.ui.SettingsScreen
import com.example.profilemanager.ui.StorageAnalysisScreen
import com.example.profilemanager.ui.VaultScreen
import com.example.profilemanager.ui.theme.ProFileManagerTheme

class ProFileManagerApp : Application() {
    val settingsRepository by lazy { SettingsRepository(this) }
    val fileEngineRepository by lazy { FileEngineRepository(this) }
    val vaultManager by lazy { VaultManager(this) }
    val aiEngine by lazy { AiEngine(this) }
    val archiveManager by lazy { ArchiveManager() }
    val ocrManager by lazy { OcrManager() }
    val translationManager by lazy { TranslationManager(this) }
}

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            val app = applicationContext as ProFileManagerApp
            val s by app.settingsRepository.settingsFlow.collectAsState(initial = Settings())
            val dark = when (s.themePreference) {
                ThemePreference.DARK -> true
                ThemePreference.LIGHT -> false
                else -> androidx.compose.foundation.isSystemInDarkTheme()
            }
            ProFileManagerTheme(darkTheme = dark) {
                AppRoot()
            }
        }
    }
}

@Composable
fun AppRoot() {
    val context = LocalContext.current
    val app = context.applicationContext as ProFileManagerApp
    val snackbar = remember { SnackbarHostState() }
    var tab by remember { mutableStateOf(0) }

    val titles = listOf("الملفات", "وحدات التخزين", "الذكاء والأدوات", "تحليل التخزين", "الخزنة الآمنة", "الإعدادات")

    CompositionLocalProvider(LocalLayoutDirection provides LayoutDirection.Rtl) {
        Scaffold(
            modifier = Modifier.fillMaxSize(),
            snackbarHost = { SnackbarHost(snackbar) },
            topBar = {
                TopAppBar(
                    title = { Text(titles[tab], style = MaterialTheme.typography.titleLarge) },
                    colors = TopAppBarDefaults.topAppBarColors(
                        containerColor = MaterialTheme.colorScheme.background
                    )
                )
            },
            bottomBar = {
                NavigationBar {
                    NavigationBarItem(
                        selected = tab == 0,
                        onClick = { tab = 0 },
                        icon = { Icon(Icons.Default.Folder, contentDescription = null) },
                        label = { Text("الملفات") }
                    )
                    NavigationBarItem(
                        selected = tab == 1,
                        onClick = { tab = 1 },
                        icon = { Icon(Icons.Default.Folder, contentDescription = null) },
                        label = { Text("USB / SD") }
                    )
                    NavigationBarItem(
                        selected = tab == 2,
                        onClick = { tab = 2 },
                        icon = { Icon(Icons.Default.Search, contentDescription = null) },
                        label = { Text("الذكاء") }
                    )
                    NavigationBarItem(
                        selected = tab == 3,
                        onClick = { tab = 3 },
                        icon = { Icon(Icons.Default.Build, contentDescription = null) },
                        label = { Text("التحليل") }
                    )
                    NavigationBarItem(
                        selected = tab == 4,
                        onClick = { tab = 4 },
                        icon = { Icon(Icons.Default.Lock, contentDescription = null) },
                        label = { Text("الخزنة") }
                    )
                    NavigationBarItem(
                        selected = tab == 5,
                        onClick = { tab = 5 },
                        icon = { Icon(Icons.Default.Settings, contentDescription = null) },
                        label = { Text("الإعدادات") }
                    )
                }
            }
        ) { padding ->
            Box(Modifier.fillMaxSize().padding(padding)) {
                when (tab) {
                    0 -> FilesScreen(app)
                    1 -> ExternalStorageScreen()
                    2 -> AiToolsScreen(app)
                    3 -> StorageAnalysisScreen(app)
                    4 -> VaultScreen(app)
                    else -> SettingsScreen(app)
                }
            }
        }
    }
}
'''
}


OVERRIDES.update({
    "app/src/main/java/com/example/profilemanager/ui/ExternalStorageScreen.kt": r'''@file:OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)
package com.example.profilemanager.ui

import android.content.Intent
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ArrowBack
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Usb
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.documentfile.provider.DocumentFile

@Composable
fun ExternalStorageScreen() {
    val context = LocalContext.current
    val prefs = remember { context.getSharedPreferences("external_storage", 0) }
    var rootUri by remember { mutableStateOf(prefs.getString("tree_uri", null)?.let(Uri::parse)) }
    var currentUri by remember { mutableStateOf(rootUri) }
    var files by remember { mutableStateOf<List<DocumentFile>>(emptyList()) }
    var status by remember { mutableStateOf("اختر بطاقة SD أو وحدة USB أو مجلدًا لمنحه للتطبيق") }
    var refreshKey by remember { mutableIntStateOf(0) }

    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { uri ->
        if (uri != null) {
            runCatching {
                context.contentResolver.takePersistableUriPermission(
                    uri,
                    Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION
                )
                prefs.edit().putString("tree_uri", uri.toString()).apply()
                rootUri = uri
                currentUri = uri
                status = "تم ربط وحدة التخزين الخارجية"
                refreshKey++
            }.onFailure { status = "تعذر حفظ صلاحية وحدة التخزين: ${it.message}" }
        }
    }

    LaunchedEffect(currentUri, refreshKey) {
        files = currentUri?.let { uri ->
            DocumentFile.fromTreeUri(context, rootUri ?: uri)?.let { root ->
                fun find(doc: DocumentFile, target: Uri): DocumentFile? {
                    if (doc.uri == target) return doc
                    return doc.listFiles().firstNotNullOfOrNull { child ->
                        if (child.isDirectory) find(child, target) else null
                    }
                }
                val current = if (uri == root.uri) root else find(root, uri)
                current?.listFiles()?.sortedWith(compareBy<DocumentFile> { !it.isDirectory }.thenBy { it.name?.lowercase().orEmpty() })
            }
        }.orEmpty()
    }

    Column(Modifier.fillMaxSize().padding(12.dp)) {
        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(14.dp)) {
                Text("بطاقات الذاكرة وUSB OTG", style = MaterialTheme.typography.titleLarge)
                Text(status, style = MaterialTheme.typography.bodyMedium)
                Spacer(Modifier.height(8.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = { picker.launch(rootUri) }) { Text(if (rootUri == null) "ربط وحدة تخزين" else "تغيير الوحدة") }
                    if (rootUri != null) OutlinedButton(onClick = {
                        currentUri = rootUri
                        refreshKey++
                    }) { Icon(Icons.Default.Refresh, null); Text(" تحديث") }
                }
            }
        }
        Spacer(Modifier.height(8.dp))
        if (rootUri != null && currentUri != rootUri) {
            TextButton(onClick = {
                currentUri = rootUri
            }) { Icon(Icons.Default.ArrowBack, null); Text("رجوع") }
        }
        LazyColumn(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            items(files, key = { it.uri.toString() }) { item ->
                ListItem(
                    headlineContent = { Text(item.name ?: "بدون اسم") },
                    supportingContent = { Text(if (item.isDirectory) "مجلد" else item.type ?: "ملف") },
                    leadingContent = { Icon(Icons.Default.Folder, null) },
                    modifier = Modifier.clickable {
                        if (item.isDirectory) currentUri = item.uri
                        else {
                            val mime = item.type ?: "*/*"
                            val intent = Intent(Intent.ACTION_VIEW).setDataAndType(item.uri, mime)
                                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                            runCatching { context.startActivity(intent) }
                                .onFailure { status = "لا يوجد تطبيق لفتح هذا الملف" }
                        }
                    }
                )
                HorizontalDivider()
            }
        }
        if (rootUri != null) {
            TextButton(onClick = {
                prefs.edit().remove("tree_uri").apply()
                rootUri = null
                currentUri = null
                files = emptyList()
                status = "تم فصل وحدة التخزين من التطبيق"
            }) { Text("فصل الوحدة") }
        }
    }
}
''',
})

for path, body in OVERRIDES.items():
    files[path] = body

shutil.rmtree(OUT, ignore_errors=True)
for path, body in files.items():
    dst = os.path.join(OUT, path)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with open(dst, "w", encoding="utf-8") as f:
        f.write(body)

print(f"✓ {len(files)} files written to {OUT} (v2.1 upgrades applied)")
