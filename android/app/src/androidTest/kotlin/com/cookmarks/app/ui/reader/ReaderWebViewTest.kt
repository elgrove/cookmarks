package com.cookmarks.app.ui.reader

import android.annotation.SuppressLint
import android.util.Log
import android.webkit.WebView
import android.view.ViewGroup
import androidx.activity.compose.setContent
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.rule.ActivityTestRule
import com.cookmarks.app.MainActivity
import com.cookmarks.app.offline.OfflineStore
import com.cookmarks.app.api.Api
import com.cookmarks.app.api.BookDetail
import com.cookmarks.app.api.RecipeIndexEntry
import com.cookmarks.app.api.ReadingState
import com.cookmarks.app.api.RecipeNeighbour
import com.cookmarks.app.ui.theme.CookmarksTheme
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test

/** Runs the packaged reader through Android's own WebView and request handler. */
class ReaderWebViewTest {
    @get:Rule val activity = ActivityTestRule(MainActivity::class.java)
    private val instrumentation = InstrumentationRegistry.getInstrumentation()

    @Test fun local_epub_opens_and_turns_pages() = exercise()

    @Test fun stale_resume_position_falls_back_to_a_readable_page() =
        exercise("epubcfi(/6/999998!/4/2:0)")

    @SuppressLint("SetJavaScriptEnabled")
    private fun exercise(resumeOverride: String? = null) {
        val account = "reader-test"
        OfflineStore.account.value = account
        val file = OfflineStore.binaryFile("/api/books/reader-fixture/file", account)
        file.parentFile!!.mkdirs()
        ZipOutputStream(file.outputStream()).use { zip ->
            fun entry(name: String, text: String) {
                zip.putNextEntry(ZipEntry(name)); zip.write(text.toByteArray()); zip.closeEntry()
            }
            entry("mimetype", "application/epub+zip")
            entry("META-INF/container.xml", """<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="book.opf" media-type="application/oebps-package+xml"/></rootfiles></container>""")
            entry("book.opf", """<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">test</dc:identifier><dc:title>Test book</dc:title><dc:language>en</dc:language></metadata><manifest><item id="one" href="one.xhtml" media-type="application/xhtml+xml"/><item id="two" href="two.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="one"/><itemref idref="two"/></spine></package>""")
            for (name in listOf("one", "two")) {
                entry("$name.xhtml", """<html xmlns="http://www.w3.org/1999/xhtml"><head><title>$name</title></head><body><h1>Test Soup</h1>${"<p>Read the recipe and prepare the ingredients.</p>".repeat(100)}</body></html>""")
            }
        }
        val source = InstrumentationRegistry.getArguments().getString("source")
        if (source != null) java.io.File(activity.activity.filesDir, source).copyTo(file, overwrite = true)
        var payload = InstrumentationRegistry.getArguments().getString("payload")?.let {
            java.io.File(activity.activity.filesDir, it).readText()
        } ?: """{"book":{"title":"Test book","has_epub":true,"reading":null},"recipes":[{"id":"recipe-a","name":"Test Soup","is_favourite":false,"epub_cfi":null}],"size":${file.length()},"twoPages":true,"dark":false}"""
        if (resumeOverride != null) {
            val json = Api.json.parseToJsonElement(payload).jsonObject
            payload = JsonObject(json + ("book" to JsonObject(json.getValue("book").jsonObject +
                ("reading" to JsonObject(mapOf("location" to JsonPrimitive(resumeOverride))))))).toString()
        }
        lateinit var view: WebView
        instrumentation.runOnMainSync { WebView.setWebContentsDebuggingEnabled(true) }
        runBlocking(Dispatchers.IO) {
            val json = Api.json.parseToJsonElement(payload).jsonObject
            val recipes = Api.json.decodeFromJsonElement(kotlinx.serialization.builtins.ListSerializer(RecipeIndexEntry.serializer()), json.getValue("recipes"))
            val reading = (json.getValue("book").jsonObject["reading"] as? JsonObject)?.let { state ->
                val anchorId = (state["anchor"] as? JsonObject)?.get("id")?.jsonPrimitive?.contentOrNull
                val anchor = recipes.find { it.id == anchorId }?.let { RecipeNeighbour(it.id, it.name) }
                ReadingState("book", 0.0, anchor, state["location"]?.jsonPrimitive?.contentOrNull, false)
            }
            val book = BookDetail("reader-fixture", "Test book", "Author", null, null, "", recipes.size,
                false, json.getValue("book").jsonObject["has_epub"]?.jsonPrimitive?.booleanOrNull ?: true,
                false, null, emptyList(), emptyList(), false, reading, null)
            OfflineStore.save("/api/books/reader-fixture", book)
            OfflineStore.save("/api/books/reader-fixture/recipe-index", recipes)
        }
        instrumentation.runOnMainSync {
            activity.activity.setContent { CookmarksTheme { BookReaderScreen("reader-fixture", {}) } }
        }
        run {
            fun find(group: ViewGroup): WebView? {
                for (index in 0 until group.childCount) {
                    val child = group.getChildAt(index)
                    if (child is WebView) return child
                    if (child is ViewGroup) find(child)?.let { return it }
                }
                return null
            }
            val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(10)
            var found: WebView? = null
            while (found == null && System.nanoTime() < deadline) {
                instrumentation.runOnMainSync { found = find(activity.activity.window.decorView as ViewGroup) }
                Thread.sleep(100)
            }
            view = requireNotNull(found) { "Reader WebView was not mounted" }
        }
        try {
            val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(30)
            var state = ""
            while (System.nanoTime() < deadline) {
                state = evaluate(view, "document.querySelector('#status')?.textContent")
                if (state == "\"\"") break
                Thread.sleep(100)
            }
            assertEquals("Reader status: $state", "\"\"", state)
            val initial = evaluate(view, "document.querySelector('foliate-view').lastLocation?.cfi")
            assertNotEquals("null", initial)
            Log.i("ReaderTest", "Native view: ${view.width} x ${view.height}; JS: " + evaluate(view,
                "JSON.stringify({width:innerWidth,height:innerHeight,viewport:document.querySelector('foliate-view').getBoundingClientRect().toJSON(),body:document.body.getBoundingClientRect().toJSON()})"))
            assertEquals("true", evaluate(view, "document.querySelector('foliate-view').getBoundingClientRect().height > 100"))
            Log.i("ReaderTest", "Initial location: $initial")
            assertEquals("true", evaluate(view, "!!document.querySelector('foliate-view').renderer.getContents()[0]?.doc.body"))
            if (source == null) assertEquals("true", evaluate(view, "!!document.querySelector('foliate-view').renderer.getContents()[0]?.doc.querySelector('[data-cm-star]')"))
            evaluate(view, "document.querySelector('#next').click()")
            var next = initial
            val turnDeadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5)
            while (next == initial && System.nanoTime() < turnDeadline) {
                Thread.sleep(100)
                next = evaluate(view, "document.querySelector('foliate-view').lastLocation?.cfi")
            }
            assertNotEquals("Page did not change", initial, next)
        } finally {
            instrumentation.runOnMainSync { activity.activity.setContent {} }
            instrumentation.waitForIdleSync()
            file.delete()
        }
    }

    private fun evaluate(view: WebView, expression: String): String {
        val latch = CountDownLatch(1)
        var result = "null"
        instrumentation.runOnMainSync { view.evaluateJavascript(expression) { result = it; latch.countDown() } }
        check(latch.await(5, TimeUnit.SECONDS)) { "WebView did not reply" }
        return result
    }
}
