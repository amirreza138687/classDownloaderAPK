package com.amirreza.classdownloader

import android.annotation.SuppressLint
import android.content.ContentValues
import android.content.Intent
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.provider.MediaStore
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.net.URLDecoder

class MainActivity : AppCompatActivity() {

    private lateinit var webView: WebView
    private lateinit var engine: ClassEngine
    private lateinit var server: LocalWebServer
    private var filePathCallback: ValueCallback<Array<Uri>>? = null

    private val filePickerLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { result ->
        val uris = if (result.resultCode == RESULT_OK && result.data != null) {
            val data = result.data!!
            data.data?.let { arrayOf(it) }
        } else {
            null
        }
        filePathCallback?.onReceiveValue(uris)
        filePathCallback = null
    }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        window.statusBarColor = Color.parseColor("#070B14")
        window.navigationBarColor = Color.parseColor("#070B14")

        engine = ClassEngine(applicationContext)
        server = LocalWebServer(applicationContext, engine, 0)
        server.start()

        webView = WebView(this)
        webView.setBackgroundColor(Color.parseColor("#070B14"))
        setContentView(webView)

        webView.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = true
            allowContentAccess = true
            mediaPlaybackRequiresUserGesture = false
            mixedContentMode = WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE
            cacheMode = WebSettings.LOAD_NO_CACHE
        }

        webView.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                val url = request.url
                val host = url.host ?: ""
                if (host != "127.0.0.1" && host != "localhost") {
                    startActivity(Intent(Intent.ACTION_VIEW, url))
                    return true
                }
                if (url.path == "/api/download") {
                    val filePath = url.getQueryParameter("file")
                    if (!filePath.isNullOrBlank()) {
                        saveOutputToPublicDownloads(File(filePath))
                    }
                    return true
                }
                return false
            }
        }

        webView.webChromeClient = object : WebChromeClient() {
            override fun onShowFileChooser(
                webView: WebView,
                filePathCallback: ValueCallback<Array<Uri>>,
                fileChooserParams: FileChooserParams
            ): Boolean {
                this@MainActivity.filePathCallback?.onReceiveValue(null)
                this@MainActivity.filePathCallback = filePathCallback
                val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                    addCategory(Intent.CATEGORY_OPENABLE)
                    type = "*/*"
                    putExtra(Intent.EXTRA_MIME_TYPES, arrayOf("application/zip", "application/x-zip-compressed", "*/*"))
                }
                filePickerLauncher.launch(intent)
                return true
            }
        }

        webView.setDownloadListener { url, _, _, _, _ ->
            try {
                val uri = Uri.parse(url)
                if (uri.path == "/api/download") {
                    val fp = uri.getQueryParameter("file")
                    if (!fp.isNullOrBlank()) {
                        saveOutputToPublicDownloads(File(URLDecoder.decode(fp, "UTF-8")))
                        return@setDownloadListener
                    }
                }
                startActivity(Intent(Intent.ACTION_VIEW, uri))
            } catch (_: Exception) {}
        }

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (webView.canGoBack()) webView.goBack() else finish()
            }
        })

        webView.loadUrl("http://127.0.0.1:${server.listeningPort}/")
    }

    private fun saveOutputToPublicDownloads(srcFile: File) {
        if (!srcFile.isFile) {
            Toast.makeText(this, "فایل پیدا نشد.", Toast.LENGTH_SHORT).show()
            return
        }
        engine.executor.execute {
            try {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    val values = ContentValues().apply {
                        put(MediaStore.Downloads.DISPLAY_NAME, srcFile.name)
                        put(MediaStore.Downloads.RELATIVE_PATH, "${Environment.DIRECTORY_DOWNLOADS}/ClassDownloader")
                        put(MediaStore.Downloads.IS_PENDING, 1)
                    }
                    val uri = contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                        ?: throw IllegalStateException("خطا در ذخیره فایل")
                    contentResolver.openOutputStream(uri)?.use { out ->
                        FileInputStream(srcFile).use { it.copyTo(out) }
                    }
                    values.clear()
                    values.put(MediaStore.Downloads.IS_PENDING, 0)
                    contentResolver.update(uri, values, null, null)
                } else {
                    val dir = File(
                        Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS),
                        "ClassDownloader"
                    ).apply { mkdirs() }
                    val dst = File(dir, srcFile.name)
                    FileInputStream(srcFile).use { input ->
                        FileOutputStream(dst).use { output -> input.copyTo(output) }
                    }
                }
                runOnUiThread {
                    Toast.makeText(
                        this,
                        "در پوشه Downloads/ClassDownloader ذخیره شد ✅",
                        Toast.LENGTH_LONG
                    ).show()
                }
            } catch (e: Exception) {
                runOnUiThread {
                    Toast.makeText(this, "خطا در ذخیره فایل: ${e.message}", Toast.LENGTH_LONG).show()
                }
            }
        }
    }

    override fun onDestroy() {
        super.onDestroy()
        try {
            server.stop()
        } catch (_: Exception) {}
        engine.executor.shutdownNow()
    }
}
