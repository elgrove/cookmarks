package com.cookmarks.app.offline

import android.content.Context
import android.util.Log
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import com.cookmarks.app.api.*
import java.io.IOException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.encodeToString
import retrofit2.HttpException
import okhttp3.Request

private class DownloadRejected(message: String) : IOException(message)

class OfflineWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    companion object { private val syncLock = Mutex(); private const val TAG = "OfflineWorker" }

    override suspend fun doWork(): Result = syncLock.withLock { performWork() }

    private suspend fun performWork(): Result {
        val account = OfflineStore.account.value
        if (account.isEmpty() || !OfflineStore.canOpenOffline()) return Result.success()
        return try {
            if (Api.remote.me().id != account || !active(account)) return Result.success()
            // Sync, refresh and downloads fail independently: one broken stage must not
            // starve the others, which would leave stale data and stalled downloads forever.
            try {
                sync(account)
            } catch (e: CancellationException) { throw e
            } catch (e: Exception) { Log.w(TAG, "Sync failed; continuing with refresh and downloads", e) }
            if (!active(account)) return Result.success()
            if (inputData.getBoolean("refresh", true)) {
                try {
                    refresh(account)
                } catch (e: CancellationException) { throw e
                } catch (e: Exception) { Log.w(TAG, "Refresh failed; continuing with downloads", e) }
            }
            var waiting = false
            for (download in OfflineStore.dao.downloads(account)) {
                if (!active(account)) return Result.success()
                if (download.state !in setOf("queued", "downloading", "waiting", "paused")) continue
                if (download.automatic && !OfflineStore.autoDownload) {
                    OfflineStore.dao.put(download.copy(state = "paused"))
                    continue
                }
                if (!OfflineStore.connectionAllowed()) {
                    OfflineStore.dao.put(download.copy(state = "waiting", error = null))
                    waiting = true
                    continue
                }
                try {
                    download(download)
                } catch (e: CancellationException) { throw e
                } catch (e: Exception) {
                    val current = OfflineStore.dao.download(account, download.bookId)
                    if (active(account) && current != null && current.state in setOf("queued", "downloading")) {
                        val permanent = e is DownloadRejected
                        OfflineStore.dao.put(download.copy(state = if (permanent) "failed" else "waiting",
                            error = if (permanent) e.message else "Connection interrupted. Download will retry."))
                        if (!permanent) waiting = true
                    }
                }
            }
            OfflineStore.revision.value++
            if (waiting || OfflineStore.dao.pending(account).isNotEmpty() ||
                OfflineStore.dao.downloads(account).any { it.state in setOf("queued", "waiting") }) Result.retry() else Result.success()
        } catch (e: CancellationException) { throw e
        } catch (e: Exception) {
            Log.w(TAG, "Offline run failed; will retry", e)
            Result.retry()
        }
    }

    private fun active(account: String) = account == OfflineStore.account.value && !isStopped

    private suspend fun sync(account: String) {
        for (operation in OfflineStore.dao.pending(account)) {
            if (!active(account)) return
            var applied = false
            try {
                applied = apply(operation, account)
            } catch (error: CancellationException) { throw error
            } catch (error: HttpException) {
                if (error.code() == 404) applied = true // target gone server-side; the local intent is spent
                else Log.w(TAG, "Sync op ${operation.kind}/${operation.target} rejected (${error.code()}); it stays queued", error)
            } catch (error: Exception) {
                // One failed operation stays queued for a later run instead of aborting the rest.
                Log.w(TAG, "Sync op ${operation.kind}/${operation.target} failed; it stays queued", error)
            }
            if (!active(account)) return
            if (applied) OfflineStore.dao.acknowledge(operation.id)
        }
    }

    /** Applies one pending operation; false leaves it queued (for example when the account changed mid-run). */
    private suspend fun apply(operation: Pending, account: String): Boolean {
        when (operation.kind) {
            "membership" -> {
                val (originalId, recipeId) = operation.target.split('/')
                val listId = OfflineStore.dao.document(account, "/list-alias/$originalId") ?: originalId
                if (operation.body == "true") Api.remote.addToList(listId, ListRecipeRef(recipeId))
                else Api.remote.removeFromList(listId, recipeId)
            }
            "queue" -> if (operation.body == "true") Api.remote.queueBook(operation.target)
                else Api.remote.unqueueBook(operation.target)
            "read-state" -> if (operation.body == "true") Api.remote.markBookRead(operation.target)
                else Api.remote.resetBookProgress(operation.target)
            "create-list" -> {
                val body = Api.json.decodeFromString<ListCreate>(operation.body)
                val previous = operation.baseline?.let { Api.json.decodeFromString<List<String>>(it) }.orEmpty()
                val existing = Api.remote.lists().firstOrNull { it.name == body.name && it.id !in previous }
                val created = existing ?: Api.remote.createList(body)
                if (!active(account)) return false
                OfflineStore.dao.put(Document(account, "/list-alias/${operation.target}", created.id))
            }
            "reading" -> {
                val update = Api.json.decodeFromString<ReadingUpdate>(operation.body)
                val remote = Api.remote.book(operation.target)
                val baseline = operation.baseline?.let { Api.json.decodeFromString<ReadingState?>(it) }
                // A reset made on another device takes precedence over older offline progress.
                if (remote.reading != null || baseline == null) {
                    val changed = remote.reading != baseline
                    val saved = Api.remote.updateReading(operation.target, update.copy(
                        location = if (changed) ReadingMerge.furthest(remote.reading?.location, update.location)
                            else update.location,
                    ))
                    if (!active(account)) return false
                    OfflineStore.db.runInTransaction {
                        val current = OfflineStore.dao.pending(account).firstOrNull { it.kind == "reading" && it.target == operation.target }
                        if (current?.id == operation.id) {
                            val cached = OfflineStore.cachedFor<BookDetail>(account, "/api/books/${operation.target}")
                            if (cached != null) OfflineStore.saveFor(account, "/api/books/${operation.target}", cached.copy(reading = saved))
                        }
                    }
                } else {
                    if (!active(account)) return false
                    OfflineStore.saveFor(account, "/api/books/${operation.target}", remote)
                }
            }
        }
        return true
    }

    private suspend fun refresh(account: String) {
        val me = Api.remote.me()
        val books = Api.remote.books()
        val queue = Api.remote.readingQueue()
        val lists = Api.remote.lists()
        val home = Api.remote.home()
        val listDetails = lists.map { Api.remote.list(it.id) }
        if (!active(account)) return
        OfflineStore.db.runInTransaction {
            OfflineStore.saveFor(account, "/api/auth/me", me)
            val localBooks = OfflineStore.cachedFor<List<BookSummary>>(account, "/api/books").orEmpty().associateBy { it.id }
            val reading = OfflineStore.dao.pending(account).filter { it.kind in setOf("reading", "read-state") }.map { it.target }.toSet()
            OfflineStore.saveFor(account, "/api/books", books.map { book ->
                if (book.id in reading) book.copy(progress = localBooks[book.id]?.progress) else book
            })
            val queueChanges = OfflineStore.dao.pending(account).filter { it.kind == "queue" }.associateBy { it.target }
            val localQueue = OfflineStore.cachedFor<List<QueuedBook>>(account, "/api/reading-queue").orEmpty()
            OfflineStore.saveFor(account, "/api/reading-queue", queue.filter { queueChanges[it.id]?.body != "false" } +
                localQueue.filter { queueChanges[it.id]?.body == "true" && queue.none { remote -> remote.id == it.id } })
            val creating = OfflineStore.dao.pending(account).filter { it.kind == "create-list" }.map { it.target }.toSet()
            val localLists = OfflineStore.cachedFor<List<ListSummary>>(account, "/api/lists").orEmpty()
            OfflineStore.saveFor(account, "/api/lists", lists + localLists.filter { it.id in creating })
            val localHome = OfflineStore.cachedFor<HomeData>(account, "/api/home")
            OfflineStore.saveFor(account, "/api/home", if (reading.isEmpty() || localHome == null) home else home.copy(
                continue_reading = home.continue_reading.filterNot { it.id in reading } +
                    localHome.continue_reading.filter { it.id in reading },
            ))
            val membershipsPending = OfflineStore.dao.pending(account).any { it.kind == "membership" }
            if (!membershipsPending) listDetails.forEach { OfflineStore.saveFor(account, "/api/lists/${it.id}", it) }
        }
        if (OfflineStore.autoDownload) queue.forEach { book ->
            if (OfflineStore.dao.download(account, book.id) == null &&
                !OfflineStore.prefs.getBoolean("removed-$account-${book.id}", false)) {
                OfflineStore.dao.put(Download(account, book.id, book.title, automatic = true))
            }
        }
        val cachedBooks = OfflineStore.dao.documents(account).map { it.path }
            .filter { Regex("/api/books/[^/]+$").matches(it) }.map { it.substringAfterLast('/') }
        for (id in cachedBooks) {
            if (!active(account)) return
            try {
                val book = Api.remote.book(id)
                val index = Api.remote.recipeIndex(id)
                if (!active(account)) return
                saveBook(account, book, index)
                if (OfflineStore.dao.download(account, id)?.state != "ready") continue
                for (entry in index) {
                    if (!active(account)) return
                    val recipe = OfflineStore.cachedFor<RecipeDetail>(account, "/api/recipes/${entry.id}") ?: continue
                    val membership = listDetails.map { list ->
                        ListMembership(list.id, list.name, list.is_default, list.recipes.any { it.id == entry.id })
                    }
                    saveRecipe(account, recipe.copy(is_favourite = entry.is_favourite), membership)
                }
            } catch (error: HttpException) {
                if (error.code() != 404) throw error
            }
        }
    }

    private fun saveBook(account: String, book: BookDetail, index: List<RecipeIndexEntry>) = OfflineStore.db.runInTransaction {
        val pending = OfflineStore.dao.pending(account)
        val local = OfflineStore.cachedFor<BookDetail>(account, "/api/books/${book.id}")
        OfflineStore.saveFor(account, "/api/books/${book.id}", if (pending.any { it.kind in setOf("reading", "read-state") && it.target == book.id } && local != null)
            book.copy(reading = local.reading, resume_recipe = local.resume_recipe) else book)
        val previous = OfflineStore.cachedFor<List<RecipeIndexEntry>>(account, "/api/books/${book.id}/recipe-index").orEmpty().associateBy { it.id }
        OfflineStore.saveFor(account, "/api/books/${book.id}/recipe-index", index.map { entry ->
            if (pending.any { it.kind == "membership" && it.target.endsWith("/${entry.id}") })
                entry.copy(is_favourite = previous[entry.id]?.is_favourite ?: entry.is_favourite) else entry
        })
    }

    private fun saveRecipe(account: String, recipe: RecipeDetail, memberships: List<ListMembership>) = OfflineStore.db.runInTransaction {
        val pending = OfflineStore.dao.pending(account).filter { it.kind == "membership" && it.target.endsWith("/${recipe.id}") }
        val local = OfflineStore.cachedFor<RecipeDetail>(account, "/api/recipes/${recipe.id}")
        OfflineStore.saveFor(account, "/api/recipes/${recipe.id}", if (pending.isNotEmpty() && local != null)
            recipe.copy(is_favourite = local.is_favourite) else recipe)
        OfflineStore.saveFor(account, "/api/recipes/${recipe.id}/lists", memberships.map { member ->
            val operation = pending.firstOrNull {
                val originalId = it.target.substringBefore('/')
                val actualId = OfflineStore.dao.document(account, "/list-alias/$originalId") ?: originalId
                actualId == member.id
            }
            if (operation == null) member else member.copy(contains = operation.body == "true")
        })
    }

    private suspend fun download(download: Download) {
        val account = download.account
        val id = download.bookId
        val book = Api.remote.book(id)
        val entries = Api.remote.recipeIndex(id)
        if (!active(account)) return
        fun current() = OfflineStore.dao.download(account, id)?.state in setOf("queued", "downloading", "waiting", "paused")
        if (!current()) return
        OfflineStore.dao.put(download.copy(state = "downloading"))
        val paths = mutableListOf("/api/books/$id/file")
        if (book.has_cover) paths += "/api/books/$id/cover/thumbnail"
        val recipes = entries.map { entry ->
            if (!active(account) || !current()) throw IOException("Download cancelled")
            val recipe = Api.remote.recipe(entry.id)
            val membership = Api.remote.recipeLists(entry.id)
            if (!active(account)) throw IOException("Account changed")
            saveRecipe(account, recipe, membership)
            if (recipe.has_image) paths += "/api/recipes/${recipe.id}/image/thumbnail"
            recipe
        }
        saveBook(account, book, entries)
        var bytes = 0L
        paths.forEachIndexed { index, path ->
            if (!active(account) || !current()) throw IOException("Download cancelled")
            if (!OfflineStore.connectionAllowed()) {
                OfflineStore.dao.put(download.copy(state = "waiting", bytes = bytes))
                return
            }
            val target = OfflineStore.binaryFile(path, account)
            val partial = java.io.File(target.path + ".part")
            if (!target.isFile) {
                try {
                    Api.client.newCall(Request.Builder().url(Api.serverUrl + path).build()).execute().use { response ->
                        if (!response.isSuccessful) {
                            if (response.code in 400..499 && response.code !in setOf(401, 408, 429))
                                throw DownloadRejected("Book file is unavailable (${response.code})")
                            throw IOException("Server response ${response.code}")
                        }
                        val body = response.body ?: throw IOException("Empty download")
                        body.byteStream().use { input -> partial.outputStream().use { output ->
                            val buffer = ByteArray(64 * 1024)
                            var sinceUpdate = 0L
                            while (true) {
                                val count = input.read(buffer)
                                if (count < 0) break
                                if (!active(account) || !current()) throw IOException("Download cancelled")
                                if (download.automatic && !OfflineStore.autoDownload) {
                                    OfflineStore.dao.put(download.copy(state = "paused", bytes = bytes))
                                    throw IOException("Automatic downloading paused")
                                }
                                if (!OfflineStore.connectionAllowed()) {
                                    OfflineStore.dao.put(download.copy(state = "waiting", bytes = bytes))
                                    throw IOException("Waiting for the selected connection")
                                }
                                output.write(buffer, 0, count)
                                bytes += count
                                sinceUpdate += count
                                if (sinceUpdate >= 512 * 1024) {
                                    OfflineStore.dao.put(download.copy(state = "downloading", bytes = bytes,
                                        progress = index * 100 / paths.size))
                                    sinceUpdate = 0
                                }
                            }
                        } }
                    }
                    if (!active(account) || !current()) throw IOException("Download cancelled")
                    if (!partial.renameTo(target)) throw IOException("Could not save book file")
                } finally { partial.delete() }
            } else bytes += target.length()
            if (!current()) { target.delete(); return }
            OfflineStore.dao.put(download.copy(state = "downloading", bytes = bytes, progress = (index + 1) * 100 / paths.size))
        }
        if (!active(account) || !current()) return
        // Every recipe, membership and required image has been stored before this state is exposed.
        check(recipes.size == entries.size)
        OfflineStore.dao.put(download.copy(state = "ready", progress = 100, bytes = bytes))
    }
}
