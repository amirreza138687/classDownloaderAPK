package com.amirreza.classdownloader

import android.content.Context
import fi.iki.elonen.NanoHTTPD
import org.json.JSONObject
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.net.URLDecoder
import java.net.URLEncoder
import java.util.UUID

class LocalWebServer(
    private val context: Context,
    private val engine: ClassEngine,
    port: Int = 0
) : NanoHTTPD("127.0.0.1", port) {

    private fun jsonResp(obj: JSONObject, status: Response.Status = Response.Status.OK): Response {
        val resp = newFixedLengthResponse(status, "application/json; charset=utf-8", obj.toString())
        resp.addHeader("Cache-Control", "no-store")
        return resp
    }

    private fun errorResp(msg: String, status: Response.Status = Response.Status.BAD_REQUEST): Response =
        jsonResp(JSONObject().put("error", msg), status)

    private fun readJsonBody(session: IHTTPSession): JSONObject {
        val len = session.headers["content-length"]?.toIntOrNull() ?: 0
        if (len <= 0) return JSONObject()
        val buf = ByteArray(len)
        var offset = 0
        while (offset < len) {
            val read = session.inputStream.read(buf, offset, len - offset)
            if (read <= 0) break
            offset += read
        }
        val raw = String(buf, 0, offset, Charsets.UTF_8)
        return if (raw.isBlank()) JSONObject() else JSONObject(raw)
    }

    private fun guessMime(name: String): String = when (name.substringAfterLast(".", "").lowercase()) {
        "html" -> "text/html; charset=utf-8"
        "css" -> "text/css; charset=utf-8"
        "js" -> "application/javascript; charset=utf-8"
        "mp3" -> "audio/mpeg"
        "m4a" -> "audio/mp4"
        "wav" -> "audio/wav"
        "mp4" -> "video/mp4"
        "pdf" -> "application/pdf"
        "txt" -> "text/plain; charset=utf-8"
        "zip" -> "application/zip"
        "png" -> "image/png"
        "jpg", "jpeg" -> "image/jpeg"
        else -> "application/octet-stream"
    }

    private fun serveAsset(relPath: String): Response {
        val clean = relPath.trimStart('/')
        return try {
            val bytes = context.assets.open("web/$clean").use { it.readBytes() }
            newFixedLengthResponse(Response.Status.OK, guessMime(clean), bytes.inputStream(), bytes.size.toLong())
        } catch (_: Exception) {
            newFixedLengthResponse(Response.Status.NOT_FOUND, MIME_PLAINTEXT, "Not Found")
        }
    }

    private fun servePreview(filePath: String, rangeHeader: String?): Response {
        val file = File(filePath)
        if (!file.isFile || !file.canonicalPath.startsWith(engine.outputDir.canonicalPath)) {
            return errorResp("File not accessible", Response.Status.FORBIDDEN)
        }
        val fileLen = file.length()
        val mime = guessMime(file.name)

        if (!rangeHeader.isNullOrBlank() && rangeHeader.startsWith("bytes=")) {
            try {
                val spec = rangeHeader.removePrefix("bytes=").substringBefore(",").trim()
                val parts = spec.split("-", limit = 2)
                val start = parts[0].toLongOrNull() ?: 0L
                val end = (parts.getOrNull(1)?.toLongOrNull() ?: (fileLen - 1)).coerceAtMost(fileLen - 1)
                if (start in 0..end && start < fileLen) {
                    val len = (end - start) + 1
                    val fis = FileInputStream(file)
                    fis.skip(start)
                    val resp = newFixedLengthResponse(Response.Status.PARTIAL_CONTENT, mime, fis, len)
                    resp.addHeader("Accept-Ranges", "bytes")
                    resp.addHeader("Content-Range", "bytes $start-$end/$fileLen")
                    return resp
                }
            } catch (_: Exception) {}
        }

        val resp = newFixedLengthResponse(Response.Status.OK, mime, FileInputStream(file), fileLen)
        resp.addHeader("Accept-Ranges", "bytes")
        return resp
    }

    private fun serveDownload(filePath: String): Response {
        val file = File(filePath)
        if (!file.isFile || !file.canonicalPath.startsWith(engine.outputDir.canonicalPath)) {
            return errorResp("File not accessible", Response.Status.FORBIDDEN)
        }
        val encoded = URLEncoder.encode(file.name, "UTF-8").replace("+", "%20")
        val resp = newFixedLengthResponse(Response.Status.OK, guessMime(file.name), FileInputStream(file), file.length())
        resp.addHeader("Content-Disposition", "attachment; filename=\"$encoded\"; filename*=UTF-8''$encoded")
        return resp
    }

    override fun serve(session: IHTTPSession): Response {
        val uri = session.uri ?: "/"
        val method = session.method

        return try {
            if (method == Method.GET) {
                when {
                    uri == "/" || uri == "/index.html" -> serveAsset("index.html")
                    uri.startsWith("/static/") -> serveAsset(uri.removePrefix("/static/"))
                    uri == "/api/status" -> jsonResp(JSONObject().apply {
                        put("app_name", "Class Downloader")
                        put("author", "AmiRRezA")
                        put("version", "2.1.0")
                        put("platform", "android")
                        put("ffmpeg_available", true)
                        put("ffprobe_available", true)
                        put("output_dir", engine.outputDir.absolutePath)
                        put("cache_dir", engine.workDir.absolutePath)
                        put("settings", engine.loadSettings())
                    })
                    uri == "/api/storage" -> jsonResp(engine.getStorageSummary())
                    uri == "/api/settings" -> jsonResp(engine.loadSettings())
                    uri == "/api/recent-zips" -> jsonResp(JSONObject().put("zips", engine.listRecentDownloadZips()))
                    uri.startsWith("/api/jobs/") -> {
                        val id = uri.removePrefix("/api/jobs/").trim('/')
                        val job = engine.jobs[id] ?: return errorResp("Job not found", Response.Status.NOT_FOUND)
                        jsonResp(job.toJson())
                    }
                    uri == "/api/download" -> {
                        val fp = session.parms["file"] ?: ""
                        serveDownload(fp)
                    }
                    uri == "/api/preview" -> {
                        val fp = session.parms["file"] ?: ""
                        servePreview(fp, session.headers["range"])
                    }
                    else -> newFixedLengthResponse(Response.Status.NOT_FOUND, MIME_PLAINTEXT, "Not Found")
                }
            } else if (method == Method.POST) {
                when (uri) {
                    "/api/parse-url" -> {
                        val body = readJsonBody(session)
                        val parsed = engine.parseAdobeConnectUrl(body.optString("url"), body.optString("name"))
                        jsonResp(JSONObject().apply {
                            put("zip_url", parsed.zipUrl)
                            put("session_id", parsed.sessionId)
                            put("domain", parsed.domain)
                            put("file_name", parsed.fileName)
                            put("has_session_param", parsed.hasSessionParam)
                        })
                    }
                    "/api/fetch-url" -> {
                        val body = readJsonBody(session)
                        val parsed = engine.parseAdobeConnectUrl(body.optString("url"), body.optString("name"))
                        val cookie = body.optString("cookie", "")
                        val insecureSsl = body.optBoolean("allow_insecure_ssl", false)

                        val job = engine.createJob("fetch", "در حال آماده‌سازی دانلود...")
                        val sessionKey = UUID.randomUUID().toString().replace("-", "").take(10)
                        val sessionDir = File(engine.workDir, sessionKey).apply { mkdirs() }
                        val zipDest = File(sessionDir, "${parsed.fileName}.zip")
                        val extractDir = File(sessionDir, "extracted")

                        engine.executor.execute {
                            try {
                                engine.downloadZip(parsed.zipUrl, zipDest, cookie, insecureSsl) { dl, total, msg ->
                                    job.downloadedBytes = dl
                                    job.totalBytes = total
                                    job.progress = if (total > 0) ((dl.toDouble() / total) * 70.0).coerceAtMost(70.0) else 25.0
                                    job.message = msg
                                }
                                job.progress = 78.0
                                job.message = "دانلود تمام شد. در حال تحلیل محتوای کلاس..."
                                val analysis = engine.analyzeSessionZip(zipDest, sessionKey, extractDir, parsed.fileName)
                                engine.sessions[sessionKey] = analysis
                                job.result = analysis
                                job.progress = 100.0
                                job.message = "تحلیل کلاس کامل شد!"
                                job.status = "done"
                            } catch (ae: AuthRequiredException) {
                                job.status = "auth_required"
                                job.progress = 0.0
                                job.message = ae.message ?: "نیاز به ورود"
                                job.error = ae.message
                                job.extra = JSONObject().apply {
                                    put("zip_url", ae.zipUrl)
                                    put("file_name", parsed.fileName)
                                    put("domain", parsed.domain)
                                }
                            } catch (t: Throwable) {
                                job.status = "error"
                                job.message = t.message ?: "خطا در دانلود یا تحلیل"
                                job.error = t.message ?: t.toString()
                            }
                        }

                        jsonResp(JSONObject().apply {
                            put("job_id", job.jobId)
                            put("zip_url", parsed.zipUrl)
                            put("file_name", parsed.fileName)
                        })
                    }
                    "/api/import-local" -> {
                        val body = readJsonBody(session)
                        val src = File(body.optString("path"))
                        if (!src.isFile || !src.extension.equals("zip", true)) {
                            return errorResp("فایل ZIP معتبر در مسیر داده‌شده پیدا نشد.")
                        }
                        val customName = body.optString("name", "")
                        val sessionName = engine.sanitizeFilename(customName.ifBlank { src.nameWithoutExtension }, "session")
                        val sessionKey = UUID.randomUUID().toString().replace("-", "").take(10)
                        val sessionDir = File(engine.workDir, sessionKey).apply { mkdirs() }
                        val zipCopy = File(sessionDir, "$sessionName.zip")
                        val extractDir = File(sessionDir, "extracted")
                        val job = engine.createJob("analyze", "در حال بررسی و تحلیل فایل ZIP...")

                        engine.executor.execute {
                            try {
                                job.progress = 20.0
                                src.copyTo(zipCopy, overwrite = true)
                                job.progress = 50.0
                                job.message = "در حال تحلیل صدا، ویدیو، PDF و چت..."
                                val analysis = engine.analyzeSessionZip(zipCopy, sessionKey, extractDir, sessionName)
                                engine.sessions[sessionKey] = analysis
                                job.result = analysis
                                job.progress = 100.0
                                job.message = "تحلیل کلاس کامل شد!"
                                job.status = "done"
                            } catch (t: Throwable) {
                                job.status = "error"
                                job.message = "خطا در تحلیل فایل ZIP: ${t.message ?: t.javaClass.simpleName}"
                                job.error = t.message ?: t.toString()
                            }
                        }
                        jsonResp(JSONObject().put("job_id", job.jobId))
                    }
                    "/api/upload-zip" -> {
                        val contentLen = session.headers["content-length"]?.toLongOrNull() ?: 0L
                        if (contentLen <= 0L) return errorResp("فایلی ارسال نشده است.")
                        val rawFilename = URLDecoder.decode(session.headers["x-filename"] ?: "session.zip", "UTF-8")
                        val sessionName = engine.sanitizeFilename(File(rawFilename).nameWithoutExtension, "session")
                        val sessionKey = UUID.randomUUID().toString().replace("-", "").take(10)
                        val sessionDir = File(engine.workDir, sessionKey).apply { mkdirs() }
                        val zipDest = File(sessionDir, "$sessionName.zip")
                        val extractDir = File(sessionDir, "extracted")

                        var remaining = contentLen
                        val buf = ByteArray(64 * 1024)
                        FileOutputStream(zipDest).use { fos ->
                            while (remaining > 0L) {
                                val read = session.inputStream.read(buf, 0, minOf(buf.size.toLong(), remaining).toInt())
                                if (read <= 0) break
                                fos.write(buf, 0, read)
                                remaining -= read
                            }
                        }

                        val job = engine.createJob("analyze", "فایل دریافت شد. در حال تحلیل محتوای کلاس...")
                        engine.executor.execute {
                            try {
                                job.progress = 45.0
                                val analysis = engine.analyzeSessionZip(zipDest, sessionKey, extractDir, sessionName)
                                engine.sessions[sessionKey] = analysis
                                job.result = analysis
                                job.progress = 100.0
                                job.message = "تحلیل کلاس کامل شد!"
                                job.status = "done"
                            } catch (t: Throwable) {
                                job.status = "error"
                                job.message = "فایل ZIP معتبر نیست یا خطایی رخ داد: ${t.message ?: t.javaClass.simpleName}"
                                job.error = t.message ?: t.toString()
                            }
                        }
                        jsonResp(JSONObject().put("job_id", job.jobId))
                    }
                    "/api/process" -> {
                        val body = readJsonBody(session)
                        val key = body.optString("session_key")
                        val options = body.optJSONObject("options") ?: JSONObject()
                        val analysis = engine.sessions[key] ?: return errorResp("اطلاعات این جلسه پیدا نشد.", Response.Status.NOT_FOUND)
                        val job = engine.createJob("process", "در حال آماده‌سازی خروجی‌های انتخابی...")

                        engine.executor.execute {
                            try {
                                val res = engine.processSessionOutputs(analysis, options) { pct, msg ->
                                    job.progress = pct
                                    job.message = msg
                                }
                                job.result = res
                                job.progress = 100.0
                                job.message = "عملیات با موفقیت به پایان رسید!"
                                job.status = "done"
                            } catch (t: Throwable) {
                                job.status = "error"
                                job.message = t.message ?: "خطا در پردازش"
                                job.error = t.message ?: t.toString()
                            }
                        }
                        jsonResp(JSONObject().put("job_id", job.jobId))
                    }
                    "/api/settings" -> jsonResp(engine.saveSettings(readJsonBody(session)))
                    "/api/storage/delete" -> {
                        val body = readJsonBody(session)
                        val deleted = engine.deleteStorageItem(body.optString("kind"), body.optString("id"))
                        jsonResp(JSONObject().apply {
                            put("deleted", deleted)
                            put("storage", engine.getStorageSummary())
                        })
                    }
                    "/api/storage/clear" -> {
                        val body = readJsonBody(session)
                        val count = engine.clearStorageBucket(body.optString("kind"))
                        jsonResp(JSONObject().apply {
                            put("deleted_count", count)
                            put("storage", engine.getStorageSummary())
                        })
                    }
                    "/api/open-folder" -> {
                        jsonResp(JSONObject().put("ok", true))
                    }
                    else -> newFixedLengthResponse(Response.Status.NOT_FOUND, MIME_PLAINTEXT, "Not Found")
                }
            } else {
                newFixedLengthResponse(Response.Status.METHOD_NOT_ALLOWED, MIME_PLAINTEXT, "Method Not Allowed")
            }
        } catch (ie: IllegalArgumentException) {
            errorResp(ie.message ?: "ورودی نامعتبر", Response.Status.BAD_REQUEST)
        } catch (e: Exception) {
            errorResp("خطای غیرمنتظره: ${e.message}", Response.Status.INTERNAL_ERROR)
        }
    }
}
