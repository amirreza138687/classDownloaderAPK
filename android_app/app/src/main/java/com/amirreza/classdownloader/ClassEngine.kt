package com.amirreza.classdownloader

import android.content.Context
import android.os.Environment
import com.arthenica.ffmpegkit.FFmpegKit
import com.arthenica.ffmpegkit.FFprobeKit
import com.arthenica.ffmpegkit.ReturnCode
import org.json.JSONArray
import org.json.JSONObject
import org.xmlpull.v1.XmlPullParser
import org.xmlpull.v1.XmlPullParserFactory
import java.io.BufferedInputStream
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.io.InputStreamReader
import java.net.HttpURLConnection
import java.net.URI
import java.net.URL
import java.net.URLEncoder
import java.security.SecureRandom
import java.security.cert.X509Certificate
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors
import java.util.zip.ZipEntry
import java.util.zip.ZipInputStream
import java.util.zip.ZipOutputStream
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.TrustManager
import javax.net.ssl.X509TrustManager

class AuthRequiredException(
    message: String,
    val zipUrl: String,
    val statusCode: Int? = null
) : Exception(message)

data class ParsedSessionUrl(
    val originalUrl: String,
    val domain: String,
    val sessionId: String,
    val fileName: String,
    val zipUrl: String,
    val hasSessionParam: Boolean
)

data class JobState(
    val jobId: String,
    val kind: String,
    @Volatile var status: String = "running",
    @Volatile var progress: Double = 0.0,
    @Volatile var message: String = "شروع عملیات...",
    @Volatile var downloadedBytes: Long = 0L,
    @Volatile var totalBytes: Long = 0L,
    @Volatile var result: JSONObject? = null,
    @Volatile var error: String? = null,
    @Volatile var extra: JSONObject = JSONObject()
) {
    fun toJson(): JSONObject = JSONObject().apply {
        put("job_id", jobId)
        put("kind", kind)
        put("status", status)
        put("progress", Math.round(progress * 10.0) / 10.0)
        put("message", message)
        put("downloaded_bytes", downloadedBytes)
        put("total_bytes", totalBytes)
        put("result", result ?: JSONObject.NULL)
        put("error", error ?: JSONObject.NULL)
        put("extra", extra)
    }
}

class ClassEngine(private val context: Context) {

    val workDir: File = File(context.filesDir, "workspace_cache").apply { mkdirs() }
    val outputDir: File = File(context.filesDir, "outputs").apply { mkdirs() }
    private val settingsFile: File = File(context.filesDir, "settings.json")

    val jobs = ConcurrentHashMap<String, JobState>()
    val sessions = ConcurrentHashMap<String, JSONObject>()
    val executor = Executors.newCachedThreadPool()

    private val internalXmlNames = setOf(
        "indexstream.xml", "mainstream.xml", "telephony.xml",
        "screenshare.xml", "cameravoip.xml"
    )

    private val docCategories = mapOf(
        "pdf" to Pair("pdf", "فایل PDF"),
        "ppt" to Pair("presentation", "پاورپوینت"),
        "pptx" to Pair("presentation", "پاورپوینت"),
        "odp" to Pair("presentation", "اسلاید"),
        "doc" to Pair("document", "فایل Word"),
        "docx" to Pair("document", "فایل Word"),
        "odt" to Pair("document", "سند متنی"),
        "xls" to Pair("spreadsheet", "فایل Excel"),
        "xlsx" to Pair("spreadsheet", "فایل Excel"),
        "csv" to Pair("spreadsheet", "فایل CSV"),
        "txt" to Pair("document", "فایل متنی"),
        "rtf" to Pair("document", "فایل متنی"),
        "epub" to Pair("document", "کتاب الکترونیکی"),
        "png" to Pair("image", "تصویر"),
        "jpg" to Pair("image", "تصویر"),
        "jpeg" to Pair("image", "تصویر"),
        "gif" to Pair("image", "تصویر"),
        "webp" to Pair("image", "تصویر"),
        "svg" to Pair("image", "تصویر برداری"),
        "bmp" to Pair("image", "تصویر"),
        "mp3" to Pair("audio_file", "فایل صوتی آپلودشده"),
        "wav" to Pair("audio_file", "فایل صوتی آپلودشده"),
        "m4a" to Pair("audio_file", "فایل صوتی آپلودشده"),
        "mp4" to Pair("video_file", "فایل ویدیویی آپلودشده"),
        "mov" to Pair("video_file", "فایل ویدیویی آپلودشده"),
        "mkv" to Pair("video_file", "فایل ویدیویی آپلودشده"),
        "rar" to Pair("archive", "فایل فشرده"),
        "7z" to Pair("archive", "فایل فشرده")
    )

    fun createJob(kind: String, message: String): JobState {
        val id = UUID.randomUUID().toString().replace("-", "").take(12)
        val job = JobState(jobId = id, kind = kind, message = message)
        jobs[id] = job
        return job
    }

    // MARK: - Settings
    fun loadSettings(): JSONObject {
        val defaults = JSONObject().apply {
            put("auto_clean_cache", false)
            put("default_video_quality", "balanced")
            put("default_audio_bitrate", "128k")
        }
        if (settingsFile.isFile) {
            try {
                val loaded = JSONObject(settingsFile.readText(Charsets.UTF_8))
                for (k in listOf("auto_clean_cache", "default_video_quality", "default_audio_bitrate")) {
                    if (loaded.has(k)) defaults.put(k, loaded.get(k))
                }
            } catch (_: Exception) {}
        }
        return defaults
    }

    fun saveSettings(updates: JSONObject): JSONObject {
        val current = loadSettings()
        for (k in listOf("auto_clean_cache", "default_video_quality", "default_audio_bitrate")) {
            if (updates.has(k)) current.put(k, updates.get(k))
        }
        settingsFile.writeText(current.toString(2), Charsets.UTF_8)
        return current
    }

    // MARK: - URL Parser
    fun sanitizeFilename(name: String, fallback: String = "session"): String {
        val cleaned = name.trim()
            .replace("\uFFFD", "")
            .replace(Regex("[<>:\"/\\\\|?*\\x00-\\x1f]+"), "_")
            .replace(Regex("\\s+"), "_")
            .replace(Regex("_+"), "_")
            .trim('.', '_')
        return cleaned.ifEmpty { fallback }
    }

    fun parseAdobeConnectUrl(rawUrl: String, customName: String = ""): ParsedSessionUrl {
        var urlText = rawUrl.trim()
        if (urlText.isEmpty()) throw IllegalArgumentException("لطفاً آدرس جلسه را وارد کنید.")
        if (!urlText.matches(Regex("^https?://.*", RegexOption.IGNORE_CASE))) {
            urlText = "https://$urlText"
        }

        val uri = try {
            URI(urlText)
        } catch (e: Exception) {
            throw IllegalArgumentException("فرمت آدرس وارد شده معتبر نیست.")
        }

        val scheme = uri.scheme ?: "https"
        val host = uri.host ?: throw IllegalArgumentException("فرمت آدرس وارد شده معتبر نیست.")
        val portPart = if (uri.port != -1) ":${uri.port}" else ""
        val domain = "$host$portPart"

        val parts = (uri.path ?: "").split("/").filter { it.isNotBlank() }
        if (parts.isEmpty()) throw IllegalArgumentException("شناسه جلسه (Session ID) در آدرس پیدا نشد.")

        val sessionId = parts[0]
        val safeName = sanitizeFilename(customName, sessionId)

        var sessionParam: String? = null
        (uri.rawQuery ?: "").split("&").forEach { pair ->
            val kv = pair.split("=", limit = 2)
            if (kv.size == 2 && kv[0].equals("session", ignoreCase = true) && kv[1].isNotBlank()) {
                sessionParam = kv[1]
            }
        }

        val encodedFileName = URLEncoder.encode(safeName, "UTF-8").replace("+", "%20")
        val zipPath = if (parts.size >= 3 && parts[1].equals("output", true) && parts[2].lowercase().endsWith(".zip")) {
            "/$sessionId/output/${parts[2]}"
        } else {
            "/$sessionId/output/$encodedFileName.zip"
        }

        val query = if (sessionParam != null) "download=zip&session=$sessionParam" else "download=zip"
        val zipUrl = "$scheme://$domain$zipPath?$query"

        return ParsedSessionUrl(
            originalUrl = rawUrl.trim(),
            domain = domain,
            sessionId = sessionId,
            fileName = safeName,
            zipUrl = zipUrl,
            hasSessionParam = sessionParam != null
        )
    }

    // MARK: - Downloader
    private fun normalizeCookieHeader(rawCookie: String): String {
        var text = rawCookie.trim()
        if (text.isEmpty()) return ""
        if (text.lowercase().startsWith("cookie:")) {
            text = text.substringAfter(":").trim()
        }
        return if (!text.contains("=")) "BREEZESESSION=$text" else text
    }

    fun downloadZip(
        zipUrl: String,
        destFile: File,
        cookie: String = "",
        allowInsecureSsl: Boolean = false,
        onProgress: (Long, Long, String) -> Unit
    ): File {
        destFile.parentFile?.mkdirs()
        val tempFile = File(destFile.parentFile, "${destFile.name}.part")
        onProgress(0L, 0L, "در حال اتصال به سرور دانشگاه...")

        val conn = (URL(zipUrl).openConnection() as HttpURLConnection).apply {
            instanceFollowRedirects = true
            connectTimeout = 30_000
            readTimeout = 30_000
            setRequestProperty("User-Agent", "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/124.0 Mobile Safari/537.36")
            setRequestProperty("Accept", "application/zip, application/octet-stream, */*")
            val ck = normalizeCookieHeader(cookie)
            if (ck.isNotEmpty()) setRequestProperty("Cookie", ck)
        }

        if (allowInsecureSsl && conn is HttpsURLConnection) {
            val trustAll = arrayOf<TrustManager>(object : X509TrustManager {
                override fun checkClientTrusted(chain: Array<X509Certificate>, authType: String) {}
                override fun checkServerTrusted(chain: Array<X509Certificate>, authType: String) {}
                override fun getAcceptedIssuers(): Array<X509Certificate> = arrayOf()
            })
            val sc = SSLContext.getInstance("TLS")
            sc.init(null, trustAll, SecureRandom())
            conn.sslSocketFactory = sc.socketFactory
            conn.setHostnameVerifier { _, _ -> true }
        }

        try {
            val status = conn.responseCode
            val contentType = (conn.contentType ?: "").lowercase()
            val totalBytes = conn.contentLengthLong.coerceAtLeast(0L)

            if (status == 401 || status == 403) {
                throw AuthRequiredException("سرور دانشگاه برای دانلود این جلسه نیاز به احراز هویت (لاگین) دارد.", zipUrl, status)
            }
            if (status == 404) {
                throw IllegalArgumentException("فایل ZIP این جلسه روی سرور پیدا نشد (خطای 404).")
            }
            if (status !in 200..299) {
                throw IllegalArgumentException("خطای سرور هنگام دانلود (کد $status).")
            }
            if (contentType.contains("text/html") || contentType.contains("application/xhtml")) {
                throw AuthRequiredException("این کلاس خصوصی است و سرور به جای فایل ZIP، صفحه ورود را برگرداند.", zipUrl, status)
            }

            var downloaded = 0L
            var checkedHeader = false
            val buffer = ByteArray(64 * 1024)

            BufferedInputStream(conn.inputStream).use { input ->
                FileOutputStream(tempFile).use { output ->
                    while (true) {
                        val read = input.read(buffer)
                        if (read <= 0) break
                        if (!checkedHeader) {
                            checkedHeader = true
                            val isZip = read >= 4 && buffer[0] == 0x50.toByte() && buffer[1] == 0x4B.toByte() &&
                                ((buffer[2] == 0x03.toByte() && buffer[3] == 0x04.toByte()) ||
                                 (buffer[2] == 0x05.toByte() && buffer[3] == 0x06.toByte()))
                            if (!isZip) {
                                tempFile.delete()
                                throw AuthRequiredException("فایل دریافتی از سرور فایل ZIP معتبر نیست (احتمالاً نیاز به لاگین دارد).", zipUrl, status)
                            }
                        }
                        output.write(buffer, 0, read)
                        downloaded += read
                        onProgress(downloaded, totalBytes, "در حال دانلود فایل کلاس...")
                    }
                }
            }

            if (downloaded == 0L) {
                tempFile.delete()
                throw IllegalArgumentException("فایل دانلود شده خالی است.")
            }
            if (destFile.exists()) destFile.delete()
            tempFile.renameTo(destFile)
            onProgress(downloaded, if (totalBytes > 0) totalBytes else downloaded, "دانلود کامل شد.")
            return destFile
        } catch (e: Exception) {
            tempFile.delete()
            throw e
        } finally {
            conn.disconnect()
        }
    }

    // MARK: - ZIP Extraction & Analysis
    private fun safeExtractZip(zipFile: File, extractDir: File): List<File> {
        extractDir.mkdirs()
        val canonicalBase = extractDir.canonicalPath + File.separator
        val extracted = mutableListOf<File>()

        ZipInputStream(BufferedInputStream(FileInputStream(zipFile))).use { zis ->
            var entry: ZipEntry? = zis.nextEntry
            val buf = ByteArray(64 * 1024)
            while (entry != null) {
                if (!entry.isDirectory) {
                    val outFile = File(extractDir, entry.name)
                    if (outFile.canonicalPath.startsWith(canonicalBase)) {
                        outFile.parentFile?.mkdirs()
                        FileOutputStream(outFile).use { fos ->
                            while (true) {
                                val n = zis.read(buf)
                                if (n <= 0) break
                                fos.write(buf, 0, n)
                            }
                        }
                        extracted.add(outFile)
                    }
                }
                zis.closeEntry()
                entry = zis.nextEntry
            }
        }
        return extracted
    }

    private fun probeFlvHeaderFallback(file: File): JSONObject {
        val result = JSONObject().apply {
            put("duration", 0.0)
            put("has_audio", false)
            put("has_video", false)
            put("width", 0)
            put("height", 0)
        }
        try {
            val header = ByteArray(9)
            FileInputStream(file).use { fis ->
                if (fis.read(header) >= 5 && header[0] == 'F'.code.toByte() && header[1] == 'L'.code.toByte() && header[2] == 'V'.code.toByte()) {
                    val flags = header[4].toInt() and 0xFF
                    result.put("has_audio", (flags and 0x04) != 0)
                    result.put("has_video", (flags and 0x01) != 0)
                    if (file.length() > 1024) result.put("duration", 1.0)
                }
            }
        } catch (_: Throwable) {}
        return result
    }

    private fun probeMedia(file: File): JSONObject {
        val result = JSONObject().apply {
            put("duration", 0.0)
            put("has_audio", false)
            put("has_video", false)
            put("width", 0)
            put("height", 0)
        }
        try {
            val session = FFprobeKit.getMediaInformation(file.absolutePath)
            val info = session.mediaInformation ?: return probeFlvHeaderFallback(file)
            val dur = info.duration?.toDoubleOrNull() ?: 0.0
            result.put("duration", Math.round(dur * 100.0) / 100.0)

            info.streams?.forEach { st ->
                val type = st.type ?: ""
                if (type == "audio") {
                    result.put("has_audio", true)
                } else if (type == "video") {
                    result.put("has_video", true)
                    result.put("width", st.width ?: 0)
                    result.put("height", st.height ?: 0)
                }
            }
            return result
        } catch (_: Throwable) {
            return probeFlvHeaderFallback(file)
        }
    }

    /**
     * Streaming XML parser (XmlPullParser) — uses tiny constant RAM even on 50MB+ mainstream.xml!
     */
    private fun parseStreamOffsets(extractDir: File): Map<String, Long> {
        val offsets = mutableMapOf<String, Long>()
        val factory = XmlPullParserFactory.newInstance()

        for (xmlName in listOf("indexstream.xml", "mainstream.xml")) {
            val xmlFile = File(extractDir, xmlName)
            if (!xmlFile.isFile) continue
            try {
                BufferedInputStream(FileInputStream(xmlFile), 64 * 1024).use { bis ->
                    val parser = factory.newPullParser()
                    parser.setInput(InputStreamReader(bis, Charsets.UTF_8))

                    var inObject = false
                    var currentTag = ""
                    var objStreamName = ""
                    var objStartTime: Long? = null

                    var event = parser.eventType
                    while (event != XmlPullParser.END_DOCUMENT) {
                        when (event) {
                            XmlPullParser.START_TAG -> {
                                currentTag = parser.name ?: ""
                                if (currentTag == "Object") {
                                    inObject = true
                                    objStreamName = ""
                                    objStartTime = null
                                }
                            }
                            XmlPullParser.TEXT, XmlPullParser.CDSECT -> {
                                if (inObject) {
                                    val txt = parser.text?.trim() ?: ""
                                    if (txt.isNotEmpty()) {
                                        if (currentTag == "streamName") {
                                            objStreamName = txt.trimStart('/', '\\')
                                        } else if (currentTag == "startTime") {
                                            objStartTime = txt.toDoubleOrNull()?.toLong()
                                        }
                                    }
                                }
                            }
                            XmlPullParser.END_TAG -> {
                                val endTag = parser.name ?: ""
                                if (endTag == "Object" && inObject) {
                                    if ((objStreamName.startsWith("cameraVoip_") || objStreamName.startsWith("screenshare_")) && objStartTime != null) {
                                        val stem = objStreamName.substringBeforeLast(".")
                                        val existing = offsets[stem]
                                        if (existing == null || objStartTime!! < existing) {
                                            offsets[stem] = objStartTime!!
                                        }
                                    }
                                    inObject = false
                                    objStreamName = ""
                                    objStartTime = null
                                }
                                currentTag = ""
                            }
                        }
                        event = parser.next()
                    }
                }
            } catch (_: Throwable) {}
            // indexstream.xml is small and usually has all streamAdded entries; skip huge mainstream.xml if already found
            if (xmlName == "indexstream.xml" && offsets.isNotEmpty()) break
        }
        return offsets
    }

    /**
     * Streaming chat extractor (XmlPullParser) — safe for large recordings without OOM.
     */
    fun extractChatMessages(extractDir: File): List<JSONObject> {
        val xmlFiles = mutableListOf<File>()
        extractDir.listFiles()
            ?.filter { it.isFile && it.name.lowercase().startsWith("ftchat") && it.name.lowercase().endsWith(".xml") }
            ?.sortedBy { it.name }
            ?.let { xmlFiles.addAll(it) }
        // Only scan mainstream.xml for chat if no ftchat*.xml exists and file is <= 12MB
        if (xmlFiles.isEmpty()) {
            val mainXml = File(extractDir, "mainstream.xml")
            if (mainXml.isFile && mainXml.length() <= 12L * 1024 * 1024) {
                xmlFiles.add(mainXml)
            }
        }

        val factory = XmlPullParserFactory.newInstance()
        val messages = mutableListOf<JSONObject>()
        val seen = HashSet<String>()

        for (xmlFile in xmlFiles) {
            try {
                BufferedInputStream(FileInputStream(xmlFile), 64 * 1024).use { bis ->
                    val parser = factory.newPullParser()
                    parser.setInput(InputStreamReader(bis, Charsets.UTF_8))

                    var msgTimeMs = 0L
                    var isChatMsg = false
                    var sender = ""
                    var body = ""
                    var currentTag = ""

                    var event = parser.eventType
                    while (event != XmlPullParser.END_DOCUMENT) {
                        when (event) {
                            XmlPullParser.START_TAG -> {
                                currentTag = (parser.name ?: "").lowercase()
                                if (currentTag == "message") {
                                    msgTimeMs = parser.getAttributeValue(null, "time")?.toDoubleOrNull()?.toLong() ?: 0L
                                    isChatMsg = false
                                    sender = ""
                                    body = ""
                                }
                            }
                            XmlPullParser.TEXT, XmlPullParser.CDSECT -> {
                                val raw = parser.text ?: ""
                                val cleaned = raw.replace(Regex("<[^>]+>"), "").trim()
                                if (cleaned.isNotEmpty()) {
                                    when (currentTag) {
                                        "string", "method" -> {
                                            if (cleaned.contains("sendMessage", true) || cleaned.contains("receiveMessage", true)) {
                                                isChatMsg = true
                                            }
                                        }
                                        "from", "fromname", "username", "sender", "author" -> {
                                            if (sender.isEmpty()) sender = cleaned
                                        }
                                        "text", "message", "body", "chatmessage" -> {
                                            if (body.isEmpty()) body = cleaned
                                        }
                                    }
                                }
                            }
                            XmlPullParser.END_TAG -> {
                                val endTag = (parser.name ?: "").lowercase()
                                if (endTag == "message") {
                                    if (body.isNotEmpty() && (isChatMsg || sender.isNotEmpty())) {
                                        val key = "$msgTimeMs|$sender|$body"
                                        if (seen.add(key)) {
                                            messages.add(JSONObject().apply {
                                                put("time_ms", msgTimeMs)
                                                put("sender", sender.ifEmpty { "کاربر" })
                                                put("text", body)
                                            })
                                        }
                                    }
                                }
                                currentTag = ""
                            }
                        }
                        event = parser.next()
                    }
                }
            } catch (_: Throwable) {}
        }

        messages.sortBy { it.getLong("time_ms") }
        return messages
    }

    private fun inspectNestedZip(nestedZip: File, nestedOutDir: File): List<JSONObject> {
        val discovered = mutableListOf<JSONObject>()
        try {
            val targetDir = File(nestedOutDir, nestedZip.nameWithoutExtension)
            ZipInputStream(BufferedInputStream(FileInputStream(nestedZip))).use { zis ->
                var entry: ZipEntry? = zis.nextEntry
                val buf = ByteArray(64 * 1024)
                while (entry != null) {
                    if (!entry.isDirectory) {
                        val baseName = File(entry.name).name
                        val ext = baseName.substringAfterLast(".", "").lowercase()
                        val cat = docCategories[ext]
                        if (cat != null) {
                            targetDir.mkdirs()
                            var dest = File(targetDir, baseName)
                            var counter = 1
                            while (dest.exists()) {
                                dest = File(targetDir, "${dest.nameWithoutExtension}_$counter.${dest.extension}")
                                counter++
                            }
                            FileOutputStream(dest).use { fos ->
                                while (true) {
                                    val n = zis.read(buf)
                                    if (n <= 0) break
                                    fos.write(buf, 0, n)
                                }
                            }
                            discovered.add(JSONObject().apply {
                                put("name", dest.name)
                                put("category", cat.first)
                                put("category_label", cat.second)
                                put("extension", ext.uppercase())
                                put("size", dest.length())
                                put("path", dest.absolutePath)
                                put("source", nestedZip.name)
                            })
                        }
                    }
                    zis.closeEntry()
                    entry = zis.nextEntry
                }
            }
        } catch (_: Exception) {}
        return discovered
    }

    fun analyzeSessionZip(zipFile: File, sessionKey: String, extractDir: File, sessionName: String): JSONObject {
        val extractedFiles = safeExtractZip(zipFile, extractDir).sortedBy { it.absolutePath }
        val streamOffsets = parseStreamOffsets(extractDir)

        val audioStreams = mutableListOf<JSONObject>()
        val screenshareStreams = mutableListOf<JSONObject>()
        val webcamStreams = mutableListOf<JSONObject>()
        val documents = mutableListOf<JSONObject>()
        val nestedDocsDir = File(extractDir, "_nested_documents")

        for (file in extractedFiles) {
            val lower = file.name.lowercase()
            if (file.absolutePath.lowercase().contains("__macosx") || lower.startsWith("._")) continue
            val ext = file.extension.lowercase()

            if (ext == "flv") {
                // Skip Adobe Connect internal data-only FLVs (no audio/video)
                if (lower.startsWith("indexstream") || lower.startsWith("mainstream") ||
                    lower.startsWith("transcriptstream") || lower.startsWith("ftchat") ||
                    lower.startsWith("ftcontent") || lower.startsWith("ftstage") ||
                    lower.startsWith("telephony")
                ) {
                    continue
                }
                val probe = probeMedia(file)
                val stem = file.nameWithoutExtension
                val offsetMs = streamOffsets[stem] ?: 0L
                val dur = probe.optDouble("duration", 0.0)
                val hasAudio = probe.optBoolean("has_audio", false)
                val hasVideo = probe.optBoolean("has_video", false)

                val item = JSONObject().apply {
                    put("name", file.name)
                    put("stem", stem)
                    put("path", file.absolutePath)
                    put("size", file.length())
                    put("offset_ms", offsetMs)
                    put("duration", dur)
                    put("has_audio", hasAudio)
                    put("has_video", hasVideo)
                    put("width", probe.optInt("width", 0))
                    put("height", probe.optInt("height", 0))
                }

                when {
                    lower.startsWith("screenshare") -> {
                        if (hasVideo && dur > 0.05) screenshareStreams.add(item)
                    }
                    lower.startsWith("cameravoip") -> {
                        if (hasAudio && dur > 0.05) audioStreams.add(item)
                        if (hasVideo && dur > 0.05) webcamStreams.add(item)
                    }
                    else -> {
                        if (hasVideo && dur > 0.05) screenshareStreams.add(item)
                        if (hasAudio && dur > 0.05) audioStreams.add(item)
                    }
                }
                continue
            }

            if (ext == "zip") {
                val nestedFound = inspectNestedZip(file, nestedDocsDir)
                if (nestedFound.isNotEmpty()) {
                    documents.addAll(nestedFound)
                } else if (!lower.startsWith("ftcontent")) {
                    documents.add(JSONObject().apply {
                        put("name", file.name)
                        put("category", "archive")
                        put("category_label", "فایل فشرده آپلودشده")
                        put("extension", "ZIP")
                        put("size", file.length())
                        put("path", file.absolutePath)
                        put("source", "اصلی")
                    })
                }
                continue
            }

            if (ext == "xml" || ext == "swf" || lower in internalXmlNames) continue

            val cat = docCategories[ext]
            if (cat != null) {
                documents.add(JSONObject().apply {
                    put("name", file.name)
                    put("category", cat.first)
                    put("category_label", cat.second)
                    put("extension", ext.uppercase())
                    put("size", file.length())
                    put("path", file.absolutePath)
                    put("source", "اصلی")
                })
            }
        }

        val allStreams = audioStreams + screenshareStreams + webcamStreams
        if (allStreams.isNotEmpty()) {
            val minOffset = allStreams.minOf { it.getLong("offset_ms") }
            if (minOffset > 0L) {
                allStreams.forEach { it.put("offset_ms", (it.getLong("offset_ms") - minOffset).coerceAtLeast(0L)) }
            }
        }

        audioStreams.sortWith(compareBy({ it.getLong("offset_ms") }, { it.getString("name") }))
        screenshareStreams.sortWith(compareBy({ it.getLong("offset_ms") }, { it.getString("name") }))
        webcamStreams.sortWith(compareBy({ it.getLong("offset_ms") }, { it.getString("name") }))

        documents.forEachIndexed { idx, doc -> doc.put("id", "doc_$idx") }
        val chatMessages = extractChatMessages(extractDir)

        var totalDuration = 0.0
        for (s in allStreams) {
            val endSec = (s.getLong("offset_ms") / 1000.0) + s.optDouble("duration", 0.0)
            if (endSec > totalDuration) totalDuration = endSec
        }

        val hasVoice = audioStreams.isNotEmpty()
        val hasScreenshare = screenshareStreams.isNotEmpty()
        val hasWebcam = webcamStreams.isNotEmpty()
        val hasVideo = hasScreenshare || hasWebcam

        return JSONObject().apply {
            put("session_key", sessionKey)
            put("session_name", sessionName.ifEmpty { zipFile.nameWithoutExtension })
            put("zip_path", zipFile.absolutePath)
            put("zip_size", zipFile.length())
            put("extract_dir", extractDir.absolutePath)
            put("total_duration", Math.round(totalDuration * 10.0) / 10.0)
            put("ffmpeg_available", true)
            put("ffprobe_available", true)
            put("capabilities", JSONObject().apply {
                put("has_voice", hasVoice)
                put("has_screenshare", hasScreenshare)
                put("has_webcam", hasWebcam)
                put("has_video", hasVideo)
                put("has_documents", documents.isNotEmpty())
                put("has_chat", chatMessages.isNotEmpty())
            })
            put("streams", JSONObject().apply {
                put("audio", JSONArray(audioStreams))
                put("screenshare", JSONArray(screenshareStreams))
                put("webcam", JSONArray(webcamStreams))
            })
            put("documents", JSONArray(documents))
            put("chat_count", chatMessages.size)
        }
    }

    // MARK: - FFmpeg Processing
    private fun runFFmpeg(args: List<String>, stepLabel: String) {
        val session = FFmpegKit.executeWithArguments(args.toTypedArray())
        if (!ReturnCode.isSuccess(session.returnCode)) {
            val logs = (session.allLogsAsString ?: "").takeLast(500)
            throw RuntimeException("خطای FFmpeg در مرحله «$stepLabel»:\n$logs")
        }
    }

    private fun buildMergedAudio(streams: List<JSONObject>, outFile: File, codec: String, bitrate: String) {
        val valid = streams.filter { it.optBoolean("has_audio", true) && File(it.getString("path")).length() > 100 }
        if (valid.isEmpty()) throw IllegalArgumentException("هیچ جریان صوتی قابل پخشی پیدا نشد.")
        val safeBr = if (bitrate in setOf("64k", "96k", "128k", "192k")) bitrate else "128k"

        if (valid.size == 1) {
            val args = mutableListOf("-y", "-i", valid[0].getString("path"), "-vn")
            if (codec == "mp3") args.addAll(listOf("-c:a", "libmp3lame", "-b:a", safeBr, outFile.absolutePath))
            else args.addAll(listOf("-c:a", "aac", "-b:a", safeBr, outFile.absolutePath))
            runFFmpeg(args, "تبدیل صدا")
            return
        }

        val minAudioOffset = valid.minOf { it.getLong("offset_ms") }
        val args = mutableListOf("-y")
        val filters = mutableListOf<String>()
        val labels = mutableListOf<String>()

        valid.forEachIndexed { idx, st ->
            args.addAll(listOf("-i", st.getString("path")))
            val delayMs = (st.getLong("offset_ms") - minAudioOffset).coerceAtLeast(0L)
            val lbl = "a$idx"
            if (delayMs > 0L) filters.add("[$idx:a]adelay=$delayMs:all=1[$lbl]")
            else filters.add("[$idx:a]anull[$lbl]")
            labels.add("[$lbl]")
        }
        filters.add("${labels.joinToString("")}amix=inputs=${valid.size}:duration=longest:dropout_transition=0:normalize=0[aout]")

        args.addAll(listOf("-filter_complex", filters.joinToString(";"), "-map", "[aout]"))
        if (codec == "mp3") args.addAll(listOf("-c:a", "libmp3lame", "-b:a", safeBr, outFile.absolutePath))
        else args.addAll(listOf("-c:a", "aac", "-b:a", safeBr, outFile.absolutePath))

        runFFmpeg(args, "ترکیب فایل‌های صوتی")
    }

    private fun buildVideoTrack(streams: List<JSONObject>, outFile: File, stepLabel: String, quality: String) {
        val (crf, preset, maxH) = when (quality) {
            "compact" -> Triple("28", "veryfast", 720)
            "high" -> Triple("19", "fast", 0)
            else -> Triple("23", "veryfast", 1080)
        }

        if (streams.size == 1) {
            val vf = if (maxH > 0) {
                "scale='if(gt(ih,$maxH),-2,trunc(iw/2)*2)':'if(gt(ih,$maxH),$maxH,trunc(ih/2)*2)'"
            } else {
                "scale=trunc(iw/2)*2:trunc(ih/2)*2"
            }
            val args = listOf(
                "-y", "-i", streams[0].getString("path"), "-an",
                "-vf", vf, "-c:v", "libx264", "-preset", preset, "-crf", crf,
                "-pix_fmt", "yuv420p", "-movflags", "+faststart", outFile.absolutePath
            )
            runFFmpeg(args, stepLabel)
            return
        }

        var targetW = streams.maxOfOrNull { it.optInt("width", 0) }?.takeIf { it > 0 } ?: 1280
        var targetH = streams.maxOfOrNull { it.optInt("height", 0) }?.takeIf { it > 0 } ?: 720
        if (maxH > 0 && targetH > maxH) {
            val ratio = maxH.toDouble() / targetH.toDouble()
            targetH = maxH
            targetW = (targetW * ratio).toInt()
        }
        targetW += targetW % 2
        targetH += targetH % 2

        val args = mutableListOf("-y")
        val filters = mutableListOf<String>()
        val labels = mutableListOf<String>()
        streams.forEachIndexed { idx, st ->
            args.addAll(listOf("-i", st.getString("path")))
            filters.add("[$idx:v]scale=$targetW:$targetH:force_original_aspect_ratio=decrease,pad=$targetW:$targetH:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=15[v$idx]")
            labels.add("[v$idx]")
        }
        filters.add("${labels.joinToString("")}concat=n=${streams.size}:v=1:a=0[vout]")
        args.addAll(listOf(
            "-filter_complex", filters.joinToString(";"), "-map", "[vout]",
            "-c:v", "libx264", "-preset", preset, "-crf", crf,
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", outFile.absolutePath
        ))
        runFFmpeg(args, stepLabel)
    }

    private fun muxVideoAndAudio(videoFile: File, audioFile: File, outFile: File, videoOffsetMs: Long, audioOffsetMs: Long) {
        val args = mutableListOf("-y")
        val relV = videoOffsetMs - audioOffsetMs
        val relA = audioOffsetMs - videoOffsetMs
        if (relV > 100L) args.addAll(listOf("-itsoffset", String.format("%.3f", relV / 1000.0)))
        args.addAll(listOf("-i", videoFile.absolutePath))
        if (relA > 100L) args.addAll(listOf("-itsoffset", String.format("%.3f", relA / 1000.0)))
        args.addAll(listOf(
            "-i", audioFile.absolutePath,
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart", outFile.absolutePath
        ))
        runFFmpeg(args, "ترکیب صدا و تصویر")
    }

    private fun jsonArrayToList(arr: JSONArray): List<JSONObject> =
        (0 until arr.length()).map { arr.getJSONObject(it) }

    fun processSessionOutputs(analysis: JSONObject, options: JSONObject, onProgress: (Double, String) -> Unit): JSONObject {
        val sessionKey = analysis.getString("session_key")
        val sessionName = sanitizeFilename(
            options.optString("output_name").ifBlank { analysis.optString("session_name") },
            "class_session"
        )
        val outDir = File(outputDir, "${sessionName}_${sessionKey.take(6)}").apply { mkdirs() }
        val tempDir = File(File(analysis.getString("extract_dir")), "_processing_tmp").apply { mkdirs() }

        val wantVoice = options.optBoolean("voice_mp3", false)
        val wantClassVideo = options.optBoolean("class_video_mp4", false)
        val wantSsOnly = options.optBoolean("screenshare_only_mp4", false)
        val wantWebcam = options.optBoolean("webcam_mp4", false)
        val wantChat = options.optBoolean("chat_txt", false)
        val wantRawZip = options.optBoolean("include_raw_zip", false)
        val docIdsArr = options.optJSONArray("document_ids") ?: JSONArray()
        val selectedDocIds = (0 until docIdsArr.length()).map { docIdsArr.getString(it) }.toSet()

        val settings = loadSettings()
        val videoQuality = options.optString("video_quality").ifBlank { settings.optString("default_video_quality", "balanced") }
        val audioBitrate = options.optString("audio_bitrate").ifBlank { settings.optString("default_audio_bitrate", "128k") }
        val autoClean = if (options.has("auto_clean_cache")) options.optBoolean("auto_clean_cache") else settings.optBoolean("auto_clean_cache", false)

        val streamsObj = analysis.getJSONObject("streams")
        val audioStreams = jsonArrayToList(streamsObj.getJSONArray("audio"))
        val ssStreams = jsonArrayToList(streamsObj.getJSONArray("screenshare"))
        val webcamStreams = jsonArrayToList(streamsObj.getJSONArray("webcam"))
        val documents = jsonArrayToList(analysis.getJSONArray("documents"))

        val outputs = mutableListOf<JSONObject>()
        var mergedAudio: File? = null

        if ((wantVoice || wantClassVideo) && audioStreams.isNotEmpty()) {
            if (wantVoice) {
                onProgress(20.0, "در حال ساخت فایل ویس کلاس (MP3)...")
                val mp3 = File(outDir, "${sessionName}_voice.mp3")
                buildMergedAudio(audioStreams, mp3, "mp3", audioBitrate)
                outputs.add(JSONObject().apply {
                    put("kind", "voice_mp3")
                    put("label", "ویس کامل کلاس (MP3)")
                    put("name", mp3.name)
                    put("path", mp3.absolutePath)
                    put("size", mp3.length())
                })
                if (wantClassVideo) mergedAudio = mp3
            } else {
                mergedAudio = File(tempDir, "merged_audio.m4a")
                buildMergedAudio(audioStreams, mergedAudio, "aac", audioBitrate)
            }
        }

        val primaryVideo = ssStreams.ifEmpty { webcamStreams }
        var builtSs: File? = null

        if ((wantClassVideo || wantSsOnly) && primaryVideo.isNotEmpty()) {
            if (wantSsOnly && ssStreams.isNotEmpty()) {
                onProgress(45.0, "در حال ساخت ویدیوی اسکرین‌شیر (بدون صدا)...")
                val ssOut = File(outDir, "${sessionName}_screenshare.mp4")
                buildVideoTrack(ssStreams, ssOut, "ساخت ویدیوی اسکرین‌شیر", videoQuality)
                builtSs = ssOut
                outputs.add(JSONObject().apply {
                    put("kind", "screenshare_only_mp4")
                    put("label", "ویدیوی اسکرین‌شیر (بدون صدا - MP4)")
                    put("name", ssOut.name)
                    put("path", ssOut.absolutePath)
                    put("size", ssOut.length())
                })
            }

            if (wantClassVideo) {
                onProgress(65.0, "در حال ساخت ویدیوی کامل کلاس (صدا + تصویر)...")
                val videoOnly = if (builtSs != null && primaryVideo === ssStreams) builtSs else {
                    File(tempDir, "primary_video.mp4").also { buildVideoTrack(primaryVideo, it, "پردازش تصویر کلاس", videoQuality) }
                }
                val finalMp4 = File(outDir, "${sessionName}_class.mp4")
                if (mergedAudio != null && mergedAudio.isFile) {
                    val vOff = primaryVideo[0].getLong("offset_ms")
                    val aOff = audioStreams.minOf { it.getLong("offset_ms") }
                    muxVideoAndAudio(videoOnly, mergedAudio, finalMp4, vOff, aOff)
                } else {
                    videoOnly.copyTo(finalMp4, overwrite = true)
                }
                outputs.add(JSONObject().apply {
                    put("kind", "class_video_mp4")
                    put("label", "ویدیوی کامل کلاس (MP4)")
                    put("name", finalMp4.name)
                    put("path", finalMp4.absolutePath)
                    put("size", finalMp4.length())
                })
            }
        }

        if (wantWebcam && webcamStreams.isNotEmpty()) {
            onProgress(78.0, "در حال ساخت ویدیوی وبکم...")
            val wTmp = File(tempDir, "webcam_only.mp4")
            buildVideoTrack(webcamStreams, wTmp, "پردازش وبکم", videoQuality)
            val wOut = File(outDir, "${sessionName}_webcam.mp4")
            if (mergedAudio != null && mergedAudio.isFile) {
                muxVideoAndAudio(wTmp, mergedAudio, wOut, webcamStreams[0].getLong("offset_ms"), audioStreams.minOf { it.getLong("offset_ms") })
            } else {
                wTmp.copyTo(wOut, overwrite = true)
            }
            outputs.add(JSONObject().apply {
                put("kind", "webcam_mp4")
                put("label", "ویدیوی وبکم (MP4)")
                put("name", wOut.name)
                put("path", wOut.absolutePath)
                put("size", wOut.length())
            })
        }

        if (selectedDocIds.isNotEmpty()) {
            onProgress(85.0, "در حال استخراج فایل‌ها و جزوه‌ها...")
            val docsDir = File(outDir, "files").apply { mkdirs() }
            for (doc in documents) {
                if (doc.getString("id") !in selectedDocIds) continue
                val src = File(doc.getString("path"))
                if (!src.isFile) continue
                val dst = File(docsDir, src.name)
                src.copyTo(dst, overwrite = true)
                outputs.add(JSONObject().apply {
                    put("kind", "document")
                    put("label", "${doc.getString("category_label")}: ${dst.name}")
                    put("name", dst.name)
                    put("path", dst.absolutePath)
                    put("size", dst.length())
                })
            }
        }

        if (wantChat) {
            onProgress(90.0, "در حال استخراج متن چت‌های کلاس...")
            val msgs = extractChatMessages(File(analysis.getString("extract_dir")))
            if (msgs.isNotEmpty()) {
                val chatFile = File(outDir, "${sessionName}_chat.txt")
                val sb = StringBuilder("متن چت‌های جلسه: $sessionName\n========================================\n\n")
                for (m in msgs) {
                    val s = (m.getLong("time_ms") / 1000L).coerceAtLeast(0L)
                    val ts = String.format("%02d:%02d:%02d", s / 3600, (s % 3600) / 60, s % 60)
                    sb.append("[$ts] ${m.getString("sender")}: ${m.getString("text")}\n")
                }
                chatFile.writeText(sb.toString(), Charsets.UTF_8)
                outputs.add(JSONObject().apply {
                    put("kind", "chat_txt")
                    put("label", "متن چت‌های کلاس (TXT)")
                    put("name", chatFile.name)
                    put("path", chatFile.absolutePath)
                    put("size", chatFile.length())
                })
            }
        }

        if (wantRawZip) {
            val rawSrc = File(analysis.getString("zip_path"))
            if (rawSrc.isFile) {
                val rawDst = File(outDir, "${sessionName}_raw.zip")
                rawSrc.copyTo(rawDst, overwrite = true)
                outputs.add(JSONObject().apply {
                    put("kind", "raw_zip")
                    put("label", "فایل ZIP خام کامل جلسه")
                    put("name", rawDst.name)
                    put("path", rawDst.absolutePath)
                    put("size", rawDst.length())
                })
            }
        }

        if (outputs.isEmpty()) throw IllegalArgumentException("هیچ خروجی‌ای انتخاب نشده است.")

        var bundleJson: JSONObject? = null
        if (outputs.size > 1) {
            onProgress(95.0, "در حال ساخت بسته یکجا برای دانلود...")
            val bundleFile = File(outDir, "${sessionName}_selected_files.zip")
            ZipOutputStream(FileOutputStream(bundleFile)).use { zos ->
                for (item in outputs) {
                    val f = File(item.getString("path"))
                    if (!f.isFile) continue
                    val arc = if (item.getString("kind") == "document") "files/${f.name}" else f.name
                    zos.putNextEntry(ZipEntry(arc))
                    f.inputStream().use { it.copyTo(zos) }
                    zos.closeEntry()
                }
            }
            bundleJson = JSONObject().apply {
                put("name", bundleFile.name)
                put("path", bundleFile.absolutePath)
                put("size", bundleFile.length())
            }
        }

        tempDir.deleteRecursively()
        var cacheCleaned = false
        if (autoClean) {
            File(workDir, sessionKey).deleteRecursively()
            cacheCleaned = true
        }

        onProgress(100.0, "همه فایل‌های درخواستی با موفقیت آماده شدند!")
        return JSONObject().apply {
            put("output_dir", outDir.absolutePath)
            put("outputs", JSONArray(outputs))
            put("bundle", bundleJson ?: JSONObject.NULL)
            put("cache_cleaned", cacheCleaned)
        }
    }

    // MARK: - Storage Manager
    private fun folderSize(f: File): Long {
        if (!f.exists()) return 0L
        if (f.isFile) return f.length()
        return f.walkTopDown().filter { it.isFile }.sumOf { it.length() }
    }

    private fun listBucket(root: File, kind: String): List<JSONObject> {
        val now = System.currentTimeMillis()
        val list = mutableListOf<JSONObject>()
        root.listFiles()?.filter { !it.name.startsWith(".") }?.forEach { child ->
            val filesArr = JSONArray()
            if (kind == "output" && child.isDirectory) {
                child.walkTopDown().filter { it.isFile && !it.name.startsWith(".") }.sortedBy { it.name }.forEach { f ->
                    filesArr.put(JSONObject().apply {
                        put("name", f.name)
                        put("path", f.absolutePath)
                        put("size", f.length())
                        put("ext", f.extension.lowercase())
                    })
                }
            }
            list.add(JSONObject().apply {
                put("id", child.name)
                put("name", child.name)
                put("kind", kind)
                put("path", child.absolutePath)
                put("size", folderSize(child))
                put("file_count", if (child.isDirectory) child.walkTopDown().count { it.isFile } else 1)
                put("mtime", child.lastModified() / 1000.0)
                put("age_seconds", ((now - child.lastModified()) / 1000L).coerceAtLeast(0L))
                put("files", filesArr)
            })
        }
        list.sortByDescending { it.getDouble("mtime") }
        return list
    }

    fun getStorageSummary(): JSONObject {
        val cacheItems = listBucket(workDir, "cache")
        val outItems = listBucket(outputDir, "output")
        val cacheBytes = cacheItems.sumOf { it.getLong("size") }
        val outBytes = outItems.sumOf { it.getLong("size") }
        return JSONObject().apply {
            put("cache_dir", workDir.absolutePath)
            put("output_dir", outputDir.absolutePath)
            put("cache_bytes", cacheBytes)
            put("output_bytes", outBytes)
            put("total_bytes", cacheBytes + outBytes)
            put("cache_count", cacheItems.size)
            put("output_count", outItems.size)
            put("cache_items", JSONArray(cacheItems))
            put("output_items", JSONArray(outItems))
        }
    }

    fun deleteStorageItem(kind: String, id: String): Boolean {
        if (id.isBlank() || id.contains("/") || id.contains("\\") || id == "." || id == "..") return false
        val base = when (kind) {
            "cache" -> workDir
            "output" -> outputDir
            else -> return false
        }
        val target = File(base, id)
        if (!target.canonicalPath.startsWith(base.canonicalPath + File.separator)) return false
        val ok = target.deleteRecursively()
        if (kind == "cache") sessions.remove(id)
        return ok
    }

    fun clearStorageBucket(kind: String): Int {
        val base = when (kind) {
            "cache" -> workDir
            "output" -> outputDir
            else -> return 0
        }
        var count = 0
        base.listFiles()?.filter { !it.name.startsWith(".") }?.forEach {
            if (it.deleteRecursively()) count++
        }
        if (kind == "cache") sessions.clear()
        return count
    }

    fun listRecentDownloadZips(): JSONArray {
        val arr = JSONArray()
        try {
            val dlDir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS)
            if (dlDir != null && dlDir.isDirectory) {
                val now = System.currentTimeMillis()
                dlDir.listFiles()?.filter { it.isFile && it.extension.equals("zip", true) }
                    ?.sortedByDescending { it.lastModified() }
                    ?.take(10)
                    ?.forEach { f ->
                        arr.put(JSONObject().apply {
                            put("name", f.name)
                            put("path", f.absolutePath)
                            put("size", f.length())
                            put("mtime", f.lastModified() / 1000.0)
                            put("age_seconds", ((now - f.lastModified()) / 1000L).coerceAtLeast(0L))
                        })
                    }
            }
        } catch (_: Exception) {}
        return arr
    }
}
