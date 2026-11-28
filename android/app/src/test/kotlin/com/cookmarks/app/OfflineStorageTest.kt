package com.cookmarks.app

import android.app.Application
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.NetworkInfo
import org.robolectric.Shadows
import org.robolectric.shadows.ShadowNetwork
import org.robolectric.shadows.ShadowNetworkCapabilities
import org.robolectric.shadows.ShadowNetworkInfo
import androidx.work.Configuration
import androidx.work.testing.SynchronousExecutor
import androidx.work.testing.WorkManagerTestInitHelper
import com.cookmarks.app.api.*
import com.cookmarks.app.offline.*
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.encodeToString
import com.cookmarks.app.ui.reader.LocalReaderClient
import com.cookmarks.app.ui.reader.probeBookSize
import androidx.work.testing.TestListenableWorkerBuilder
import androidx.work.ListenableWorker
import okhttp3.mockwebserver.MockResponse
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import okhttp3.mockwebserver.MockWebServer

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], application = Application::class, manifest = Config.NONE)
class OfflineStorageTest {
    private val server = MockWebServer()
    private lateinit var application: Application
    private val account = "user-a"
    private val bookId = "book-a"
    private val recipeId = "recipe-a"

    @Before fun prepare() = runBlocking(Dispatchers.IO) {
        application = RuntimeEnvironment.getApplication()
        WorkManagerTestInitHelper.initializeTestWorkManager(application,
            Configuration.Builder().setExecutor(SynchronousExecutor()).build())
        application.getSharedPreferences("offline-settings", 0).edit().putString("account", account).commit()
        OfflineStore.init(application)
        server.start()
        Api.init(application, server.url("/").toString())
        val recipe = Api.json.decodeFromString<RecipeDetail>(java.io.File("../../contract/recipe.example.json").readText())
            .copy(id = recipeId, book_id = bookId, is_favourite = false)
        val book = BookDetail(bookId, "Book", "Author", null, null, "", 2, false, true,
            has_pdf = false, added = null, keywords = emptyList(), recipes = emptyList(), queued = false,
            reading = null, resume_recipe = RecipeNeighbour(recipeId, recipe.name))
        OfflineStore.save("/api/books/$bookId", book)
        OfflineStore.save("/api/books", listOf(BookSummary(bookId, "Book", "Author", 2, null, false, null, emptyList())))
        OfflineStore.save("/api/books/$bookId/recipe-index", listOf(
            RecipeIndexEntry(recipeId, recipe.name, false, null), RecipeIndexEntry("recipe-b", "Second", false, null)))
        OfflineStore.save("/api/recipes/$recipeId", recipe)
        OfflineStore.save("/api/recipes/$recipeId/lists", listOf(ListMembership("favourites", "Favourites", true, false)))
        OfflineStore.save("/api/lists", listOf(ListSummary("favourites", "Favourites", true, 0)))
        OfflineStore.save("/api/lists/favourites", ListDetail("favourites", "Favourites", true, 0, emptyList()))
    }

    @After fun cleanup() {
        OfflineStore.db.close()
        application.deleteDatabase("offline.db")
        server.shutdown()
    }

    @Test fun reader_probes_size_with_one_byte_instead_of_fetching_the_book() {
        server.enqueue(MockResponse().setResponseCode(206)
            .setHeader("Content-Range", "bytes 0-0/125829120").setBody("P"))
        assertEquals(125829120L, probeBookSize(bookId))
        assertEquals("bytes=0-0", server.takeRequest().getHeader("Range"))
    }

    @Test fun reader_chunk_starts_its_stream_at_zero_for_webview() {
        val file = OfflineStore.binaryFile("/api/books/$bookId/file", account)
        file.writeBytes(ByteArray(1024) { (it % 251).toByte() })
        val response = LocalReaderClient(application, bookId, account).serveBook("bytes=600-700", chunk = true)
        assertEquals(200, response.statusCode)
        assertNull(response.responseHeaders["Content-Range"])
        assertArrayEquals(ByteArray(101) { ((600 + it) % 251).toByte() }, response.data.use { it.readBytes() })
    }

    @Test fun reader_does_not_download_a_full_remote_file_when_ranges_are_ignored() {
        server.enqueue(MockResponse().setBody("a server that ignores ranges"))
        val response = LocalReaderClient(application, bookId, account).serveBook("bytes=600-700", chunk = true)
        assertEquals(416, response.statusCode)
        assertEquals("bytes=600-700", server.takeRequest().getHeader("Range"))
    }

    @Test fun reader_proxies_remote_ranges_as_complete_local_chunks() {
        server.enqueue(MockResponse().setResponseCode(206)
            .setHeader("Content-Range", "bytes 600-700/1024").setBody("x".repeat(101)))
        val response = LocalReaderClient(application, bookId, account).serveBook("bytes=600-700", chunk = true)
        assertEquals(200, response.statusCode)
        assertNull(response.responseHeaders.keys.firstOrNull { it.equals("Content-Range", true) })
        assertEquals(101, response.data.use { it.readBytes().size })
        assertEquals("bytes=600-700", server.takeRequest().getHeader("Range"))
    }

    @Test fun favourite_changes_are_durable_and_coalesced_without_network() = runBlocking(Dispatchers.IO) {
        assertTrue(Api.service.toggleFavourite(recipeId).is_favourite)
        assertTrue(Api.service.recipe(recipeId).is_favourite)
        assertTrue(Api.service.recipeLists(recipeId).single().contains)
        assertEquals(1, Api.service.list("favourites").recipes.size)
        assertFalse(Api.service.toggleFavourite(recipeId).is_favourite)
        val pending = OfflineStore.dao.pending(account).single()
        assertEquals("membership", pending.kind)
        assertEquals("false", pending.body)
        assertEquals(0, server.requestCount)
    }

    @Test fun original_and_recipe_readers_share_progress_and_survive_restart() = runBlocking(Dispatchers.IO) {
        Api.service.updateReading(bookId, ReadingUpdate("book", recipeId, "epubcfi(/6/4!/4/2:8)"))
        Api.service.updateReading(bookId, ReadingUpdate("recipes", "recipe-b"))
        OfflineStore.db.close()
        OfflineStore.init(application)
        val state = Api.service.book(bookId).reading!!
        assertEquals("recipe-b", state.anchor!!.id)
        assertEquals("epubcfi(/6/4!/4/2:8)", state.location)
        assertEquals(1.0, state.fraction, 0.001)
        assertEquals(1, OfflineStore.dao.pending(account).size)
        assertEquals(0, server.requestCount)
    }

    @Test fun account_data_cannot_be_read_under_a_different_account() = runBlocking(Dispatchers.IO) {
        OfflineStore.account.value = "user-b"
        assertNull(OfflineStore.cached<RecipeDetail>("/api/recipes/$recipeId"))
        assertTrue(OfflineStore.dao.downloads("user-b").isEmpty())
        OfflineStore.account.value = account
        assertEquals(recipeId, Api.service.recipe(recipeId).id)
    }

    @Test fun manual_removal_preserves_library_and_blocks_automatic_redownload() = runBlocking(Dispatchers.IO) {
        OfflineStore.requestDownload(bookId, "Book")
        val file = OfflineStore.binaryFile("/api/books/$bookId/file")
        file.writeText("book")
        OfflineStore.dao.put(Download(account, bookId, "Book", state = "ready"))
        OfflineStore.cancelDownload(bookId, remove = true)
        assertFalse(file.exists())
        assertNull(OfflineStore.dao.download(account, bookId))
        assertNotNull(Api.service.book(bookId))
        assertTrue(OfflineStore.prefs.getBoolean("removed-$account-$bookId", false))
    }

    @Test fun downloaded_book_remains_after_queue_membership_changes() = runBlocking(Dispatchers.IO) {
        val file = OfflineStore.binaryFile("/api/books/$bookId/file")
        file.writeText("book")
        OfflineStore.dao.put(Download(account, bookId, "Book", state = "ready"))
        OfflineStore.save("/api/reading-queue", emptyList<QueuedBook>())
        assertEquals("ready", OfflineStore.dao.download(account, bookId)!!.state)
        assertTrue(file.isFile)
    }
    @Test fun offline_pdf_ranges_read_only_the_requested_bytes() = runBlocking(Dispatchers.IO) {
        OfflineStore.binaryFile("/api/books/$bookId/file").writeText("%PDF-123456789")
        val client = LocalReaderClient(application, bookId, account)
        val response = client.serveBook("bytes=5-8")
        assertEquals(206, response.statusCode)
        assertEquals("bytes 5-8/14", response.responseHeaders["Content-Range"])
        assertEquals("1234", response.data.use { it.readBytes().decodeToString() })
        assertEquals(0, server.requestCount)
        OfflineStore.account.value = "user-b"
        assertEquals(404, client.serveBook("bytes=0-4").statusCode)
    }

    private fun enqueueJson(body: String, code: Int = 200) {
        server.enqueue(MockResponse().setResponseCode(code).setHeader("Content-Type", "application/json").setBody(body))
    }
    private fun enqueueMe() = enqueueJson(Api.json.encodeToString(AuthMe(account, "User", false, "session")))
    private fun enqueueRefresh(book: BookDetail) {
        enqueueMe()
        enqueueJson(OfflineStore.dao.document(account, "/api/books")!!)
        enqueueJson("[]")
        enqueueJson(OfflineStore.dao.document(account, "/api/lists")!!)
        enqueueJson(Api.json.encodeToString(HomeData(emptyList(), null, emptyList(), emptyList())))
        enqueueJson(OfflineStore.dao.document(account, "/api/lists/favourites")!!)
        enqueueJson(Api.json.encodeToString(book))
        enqueueJson(OfflineStore.dao.document(account, "/api/books/$bookId/recipe-index")!!)
    }

    @Test fun sync_sends_membership_as_an_idempotent_state_then_acknowledges_it() = runBlocking(Dispatchers.IO) {
        Api.service.toggleFavourite(recipeId)
        enqueueMe()
        enqueueJson("", 204)
        enqueueRefresh(Api.service.book(bookId))
        val result = TestListenableWorkerBuilder<OfflineWorker>(application).build().doWork()
        assertEquals(ListenableWorker.Result.success(), result)
        val requests = (0 until server.requestCount).map { server.takeRequest() }
        val mutation = requests.single { it.method == "POST" }
        assertEquals("/api/lists/favourites/recipes", mutation.path)
        assertEquals(recipeId, Api.json.decodeFromString<ListRecipeRef>(mutation.body.readUtf8()).recipe_id)
        assertTrue(OfflineStore.dao.pending(account).isEmpty())
    }

    @Test fun a_server_reset_wins_over_older_offline_progress() = runBlocking(Dispatchers.IO) {
        val original = Api.service.book(bookId)
        val previous = ReadingState("book", 0.5, RecipeNeighbour(recipeId, "First"), "epubcfi(/6/2)", false)
        OfflineStore.save("/api/books/$bookId", original.copy(reading = previous))
        Api.service.updateReading(bookId, ReadingUpdate("recipes", "recipe-b"))
        enqueueMe()
        enqueueJson(Api.json.encodeToString(original))
        enqueueRefresh(original)
        val result = TestListenableWorkerBuilder<OfflineWorker>(application).build().doWork()
        assertEquals(ListenableWorker.Result.success(), result)
        val requests = (0 until server.requestCount).map { server.takeRequest() }
        assertTrue(requests.none { it.method == "PUT" })
        assertTrue(OfflineStore.dao.pending(account).isEmpty())
        assertNull(Api.service.book(bookId).reading)
    }

    @Test fun a_complete_download_stores_book_recipes_and_images_for_a_restart() = runBlocking(Dispatchers.IO) {
        val manager = application.getSystemService(ConnectivityManager::class.java)
        val shadow = Shadows.shadowOf(manager)
        shadow.clearAllNetworks()
        val network = ShadowNetwork.newInstance(42)
        val info = ShadowNetworkInfo.newInstance(NetworkInfo.DetailedState.CONNECTED, ConnectivityManager.TYPE_WIFI, 0, true, true)
        shadow.addNetwork(network, info)
        shadow.setActiveNetworkInfo(info)
        val capabilities = ShadowNetworkCapabilities.newInstance()
        Shadows.shadowOf(capabilities).addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
        Shadows.shadowOf(capabilities).addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
        Shadows.shadowOf(capabilities).addCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
        shadow.setNetworkCapabilities(network, capabilities)
        assertTrue(OfflineStore.connectionAllowed())
        val book = Api.service.book(bookId).copy(has_cover = true, has_epub = false, has_pdf = true)
        val recipe = Api.service.recipe(recipeId).copy(has_image = true)
        val index = listOf(RecipeIndexEntry(recipeId, recipe.name, false, null))
        val membership = Api.service.recipeLists(recipeId)
        OfflineStore.requestDownload(bookId, book.title)
        enqueueMe()
        enqueueRefresh(book)
        enqueueJson(Api.json.encodeToString(book))
        enqueueJson(Api.json.encodeToString(index))
        enqueueJson(Api.json.encodeToString(recipe))
        enqueueJson(Api.json.encodeToString(membership))
        server.enqueue(MockResponse().setBody("%PDF-offline-book"))
        server.enqueue(MockResponse().setBody("book-cover"))
        server.enqueue(MockResponse().setBody("recipe-image"))
        val result = TestListenableWorkerBuilder<OfflineWorker>(application).build().doWork()
        assertEquals(ListenableWorker.Result.success(), result)
        assertEquals("ready", OfflineStore.dao.download(account, bookId)!!.state)
        OfflineStore.db.close()
        OfflineStore.init(application)
        assertEquals("%PDF-offline-book", OfflineStore.binaryFile("/api/books/$bookId/file").readText())
        assertEquals("recipe-image", OfflineStore.binaryFile("/api/recipes/$recipeId/image/thumbnail").readText())
        assertEquals(recipeId, Api.service.recipeIndex(bookId).single().id)
        assertEquals(recipeId, Api.service.recipe(recipeId).id)
        assertTrue(Api.service.book(bookId).has_pdf)
    }

    @Test fun disabling_automatic_downloads_keeps_manual_downloads_available() = runBlocking(Dispatchers.IO) {
        OfflineStore.setting("auto-download", false)
        OfflineStore.requestDownload(bookId, "Manual")
        assertFalse(OfflineStore.dao.download(account, bookId)!!.automatic)
        assertEquals("queued", OfflineStore.dao.download(account, bookId)!!.state)
    }

    @Test fun a_new_list_and_membership_can_be_created_offline() = runBlocking(Dispatchers.IO) {
        val list = Api.service.createList(ListCreate("Trip meals"))
        Api.service.addToList(list.id, ListRecipeRef(recipeId))
        assertEquals(recipeId, Api.service.list(list.id).recipes.single().id)
        assertTrue(Api.service.recipeLists(recipeId).first { it.id == list.id }.contains)
        assertEquals(setOf("create-list", "membership"), OfflineStore.dao.pending(account).map { it.kind }.toSet())
        assertEquals(0, server.requestCount)
    }

    @Test fun queue_and_read_state_changes_work_offline() = runBlocking(Dispatchers.IO) {
        OfflineStore.save("/api/reading-queue", emptyList<QueuedBook>())
        Api.service.queueBook(bookId)
        assertEquals(bookId, Api.service.readingQueue().single().id)
        assertTrue(Api.service.book(bookId).queued)
        Api.service.markBookRead(bookId)
        assertTrue(Api.service.book(bookId).reading!!.finished)
        Api.service.resetBookProgress(bookId)
        assertNull(Api.service.book(bookId).reading)
        assertEquals(0, server.requestCount)
    }

}
