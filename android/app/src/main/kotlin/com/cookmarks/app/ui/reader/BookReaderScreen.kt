package com.cookmarks.app.ui.reader

import android.annotation.SuppressLint
import android.graphics.Color
import android.webkit.JavascriptInterface
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.viewinterop.AndroidView
import com.cookmarks.app.api.Api
import com.cookmarks.app.api.BookDetail
import com.cookmarks.app.api.ReadingUpdate
import com.cookmarks.app.api.RecipeIndexEntry
import com.cookmarks.app.offline.OfflineStore
import com.cookmarks.app.ui.Feedback
import com.cookmarks.app.ui.components.Loaded
import com.cookmarks.app.ui.components.rememberLoad
import com.cookmarks.app.ui.recipes.RecipeListsSheet
import com.cookmarks.app.ui.theme.CmTheme
import java.io.ByteArrayInputStream
import java.io.FilterInputStream
import java.io.InputStream
import java.io.RandomAccessFile
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.Request

@Serializable
private data class ReaderData(
    val book: BookDetail, val recipes: List<RecipeIndexEntry>, val size: Long,
    val twoPages: Boolean, val dark: Boolean,
)

private val readerWrites = CoroutineScope(SupervisorJob() + Dispatchers.IO)

@SuppressLint("SetJavaScriptEnabled")
@Composable
fun BookReaderScreen(bookId: String, onBack: () -> Unit) {
    val dark = CmTheme.colors.bg.luminance() < 0.5f
    var tick by remember { mutableStateOf(0) }
    var listRecipe by remember { mutableStateOf<String?>(null) }
    var webView by remember { mutableStateOf<WebView?>(null) }
    val account by OfflineStore.account.collectAsState()
    val state by rememberLoad(bookId, tick) {
        withContext(Dispatchers.IO) {
            val book = Api.service.book(bookId)
            val recipes = Api.service.recipeIndex(bookId)
            val file = OfflineStore.binaryFile("/api/books/$bookId/file", account)
            val size = if (file.isFile) file.length() else {
                Api.client.newCall(Request.Builder().url("${Api.serverUrl}/api/books/$bookId/file").build())
                    .execute().use { response ->
                        check(response.isSuccessful) { "Could not fetch book (${response.code})" }
                        response.body?.contentLength() ?: 0L
                    }
            }
            check(size > 0) { "Book file is unavailable. Download it before travelling." }
            ReaderData(book, recipes, size, OfflineStore.twoPages, dark)
        }
    }
    Column(Modifier.fillMaxSize()) {
        Loaded(state, onRetry = { tick++ }) { data ->
            AndroidView(
                modifier = Modifier.fillMaxSize(),
                factory = { context ->
                    WebView(context).apply {
                        webView = this
                        setBackgroundColor(if (dark) Color.rgb(22, 24, 28) else Color.rgb(250, 250, 245))
                        settings.javaScriptEnabled = true
                        settings.domStorageEnabled = false
                        settings.allowFileAccess = false
                        settings.allowContentAccess = false
                        settings.setSupportZoom(false)
                        settings.builtInZoomControls = false
                        settings.displayZoomControls = false
                        settings.javaScriptCanOpenWindowsAutomatically = false
                        webViewClient = LocalReaderClient(context, bookId, account)
                        val payload = Api.json.encodeToString(data)
                        val knownRecipes = data.recipes.map { it.id }.toSet()
                        addJavascriptInterface(object {
                            @JavascriptInterface fun bootstrap(): String = payload
                            @JavascriptInterface fun postMessage(raw: String) {
                                if (OfflineStore.account.value != account) return
                                val message = runCatching { Api.json.decodeFromString<JsonObject>(raw) }.getOrNull() ?: return
                                val type = message["type"]?.jsonPrimitive?.contentOrNull ?: return
                                val id = message["id"]?.jsonPrimitive?.contentOrNull
                                when (type) {
                                    "back" -> post { onBack() }
                                    "spread" -> message["value"]?.jsonPrimitive?.booleanOrNull?.let {
                                        OfflineStore.setting("two-pages", it)
                                    }
                                    "lists" -> if (id in knownRecipes) post { listRecipe = id }
                                    "favourite" -> if (id in knownRecipes) readerWrites.launch {
                                        try {
                                            val saved = Api.service.toggleFavourite(requireNotNull(id))
                                            post { evaluateJavascript("window.setFavourite(${Api.json.encodeToString(id)},${saved.is_favourite})", null) }
                                        } catch (e: CancellationException) { throw e
                                        } catch (_: Exception) { Feedback.show("Could not save favourite") }
                                    }
                                    "reading" -> readerWrites.launch {
                                        val recipe = message["recipeId"]?.jsonPrimitive?.contentOrNull
                                        val location = message["location"]?.jsonPrimitive?.contentOrNull
                                        if (recipe != null && recipe !in knownRecipes) return@launch
                                        if (location != null && (location.length > 4096 || !location.startsWith("epubcfi("))) return@launch
                                        try { Api.service.updateReading(bookId, ReadingUpdate("book", recipe, location))
                                        } catch (e: CancellationException) { throw e
                                        } catch (_: Exception) { Feedback.show("Could not save reading position") }
                                    }
                                }
                            }
                        }, "Native")
                        loadUrl("https://cookmarks.local/reader/index.html")
                    }
                },
            )
        }
        if (state?.isFailure == true) TextButton(onClick = onBack) { Text("Back to book") }
    }
    listRecipe?.let { id ->
        RecipeListsSheet(id, onDismiss = {
            listRecipe = null
            readerWrites.launch {
                val recipe = Api.service.recipe(id)
                webView?.post { webView?.evaluateJavascript("window.setFavourite(${Api.json.encodeToString(id)},${recipe.is_favourite})", null) }
            }
        })
    }
    DisposableEffect(Unit) {
        onDispose { webView?.removeJavascriptInterface("Native"); webView?.destroy(); webView = null }
    }
}

internal class LocalReaderClient(
    private val context: android.content.Context, private val bookId: String, private val account: String,
) : WebViewClient() {
    override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean =
        request.isForMainFrame && request.url.toString() != "https://cookmarks.local/reader/index.html"

    override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse {
        if (OfflineStore.account.value != account || request.url.host != "cookmarks.local") return missing()
        val path = request.url.path ?: return missing()
        if (path == "/book") return serveBook(request.requestHeaders.entries.firstOrNull { it.key.equals("Range", true) }?.value)
        val asset = when {
            path.startsWith("/reader/") || path.startsWith("/pdfjs/") || path.startsWith("/fonts/") -> path.removePrefix("/")
            else -> return missing()
        }
        return try {
            if (asset.contains("..")) return missing()
            val input = context.assets.open(asset)
            WebResourceResponse(mime(path), "utf-8", input)
        } catch (_: java.io.IOException) { missing() }
    }

    internal fun serveBook(range: String?): WebResourceResponse {
        if (OfflineStore.account.value != account) return missing()
        val file = OfflineStore.binaryFile("/api/books/$bookId/file", account)
        return try {
            if (file.isFile) {
                val size = file.length()
                val parsed = range?.let { Regex("bytes=(\\d+)-(\\d*)").matchEntire(it) }
                val start = parsed?.groupValues?.get(1)?.toLongOrNull() ?: 0L
                val end = minOf(parsed?.groupValues?.get(2)?.toLongOrNull() ?: size - 1, size - 1)
                if (start > end || start < 0) return missing()
                val handle = RandomAccessFile(file, "r")
                handle.seek(start)
                val length = end - start + 1
                val input = object : InputStream() {
                    var remaining = length
                    override fun read(): Int {
                        if (remaining <= 0) return -1
                        val byte = handle.read()
                        if (byte >= 0) remaining--
                        return byte
                    }
                    override fun read(buffer: ByteArray, offset: Int, count: Int): Int {
                        if (remaining <= 0) return -1
                        val read = handle.read(buffer, offset, minOf(count.toLong(), remaining).toInt())
                        if (read > 0) remaining -= read
                        return read
                    }
                    override fun close() = handle.close()
                }
                val headers = mutableMapOf("Content-Length" to length.toString(), "Accept-Ranges" to "bytes")
                if (parsed != null) headers["Content-Range"] = "bytes $start-$end/$size"
                WebResourceResponse("application/octet-stream", null, if (parsed == null) 200 else 206,
                    if (parsed == null) "OK" else "Partial Content", headers, input)
            } else {
                val builder = Request.Builder().url("${Api.serverUrl}/api/books/$bookId/file")
                range?.let { builder.header("Range", it) }
                val response = Api.client.newCall(builder.build()).execute()
                if (!response.isSuccessful || response.body == null) { response.close(); return missing() }
                WebResourceResponse(response.header("Content-Type") ?: "application/octet-stream", null,
                    response.code, response.message.ifEmpty { "OK" }, response.headers.toMap(),
                    object : FilterInputStream(response.body!!.byteStream()) {
                        override fun close() { super.close(); response.close() }
                    })
            }
        } catch (_: java.io.IOException) { missing() }
    }

    private fun missing() = WebResourceResponse("text/plain", "utf-8", 404, "Not Found", emptyMap(), ByteArrayInputStream(ByteArray(0)))
    private fun mime(path: String) = when (path.substringAfterLast('.')) {
        "js", "mjs" -> "text/javascript"
        "html" -> "text/html"
        "css" -> "text/css"
        "wasm" -> "application/wasm"
        "ttf" -> "font/ttf"
        else -> "application/octet-stream"
    }
}
