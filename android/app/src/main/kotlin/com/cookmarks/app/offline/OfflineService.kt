package com.cookmarks.app.offline

import com.cookmarks.app.api.*
import java.util.UUID
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.encodeToString

class OfflineService(private val remote: CookmarksService) : CookmarksService by remote {
    private val mutations = Mutex()
    private suspend inline fun <reified T> read(path: String, crossinline load: suspend () -> T): T =
        withContext(Dispatchers.IO) {
            val account = OfflineStore.account.value
            OfflineStore.cachedFor<T>(account, path) ?: load().also {
                if (account != OfflineStore.account.value) throw kotlinx.coroutines.CancellationException("Account changed")
                OfflineStore.saveFor(account, path, it)
            }
        }

    override suspend fun login(body: LoginRequest): AuthMe = remote.login(body).also {
        Api.needsLogin.value = false
        withContext(Dispatchers.IO) {
            OfflineStore.activate(it.id)
            OfflineStore.save("/api/auth/me", it)
        }
    }
    override suspend fun me() = read("/api/auth/me") { remote.me() }
    override suspend fun home() = read("/api/home") { remote.home() }
    override suspend fun books() = read("/api/books") { remote.books() }
    override suspend fun book(id: String) = read("/api/books/$id") { remote.book(id) }
    override suspend fun recipeIndex(id: String) = read("/api/books/$id/recipe-index") { remote.recipeIndex(id) }
    override suspend fun recipe(id: String) = read("/api/recipes/$id") { remote.recipe(id) }
    override suspend fun lists() = read("/api/lists") { remote.lists() }
    override suspend fun list(id: String): ListDetail {
        val actual = withContext(Dispatchers.IO) { OfflineStore.dao.document(OfflineStore.account.value, "/list-alias/$id") ?: id }
        return read("/api/lists/$actual") { remote.list(actual) }
    }
    override suspend fun recipeLists(id: String) = read("/api/recipes/$id/lists") { remote.recipeLists(id) }
    override suspend fun readingQueue() = read("/api/reading-queue") { remote.readingQueue() }

    override suspend fun queueBook(id: String) = setQueue(id, true)
    override suspend fun unqueueBook(id: String) = setQueue(id, false)

    private suspend fun setQueue(id: String, queued: Boolean): QueueState = withContext(Dispatchers.IO) {
        mutations.withLock {
        val account = OfflineStore.account.value
        val book = book(id)
        if (account != OfflineStore.account.value) throw kotlinx.coroutines.CancellationException("Account changed")
        OfflineStore.db.runInTransaction {
            val previous = OfflineStore.cachedFor<List<QueuedBook>>(account, "/api/reading-queue").orEmpty()
            val queue = previous.filterNot { it.id == id } + if (queued)
                listOf(QueuedBook(id, book.title, book.author, book.has_cover, book.recipe_count)) else emptyList()
            OfflineStore.saveFor(account, "/api/reading-queue", queue)
            val current = OfflineStore.cachedFor<BookDetail>(account, "/api/books/$id") ?: book
            OfflineStore.saveFor(account, "/api/books/$id", current.copy(queued = queued))
            enqueue(account, "queue", id, queued.toString())
        }
        if (queued && OfflineStore.autoDownload) OfflineStore.requestDownload(id, book.title)
        OfflineStore.schedule()
        QueueState(queued)
            }
    }

    override suspend fun createList(body: ListCreate): ListSummary = withContext(Dispatchers.IO) {
        mutations.withLock {
        val name = body.name.trim()
        require(name.isNotEmpty()) { "Enter a list name" }
        val account = OfflineStore.account.value
        val existing = lists()
        val list = ListSummary(UUID.randomUUID().toString(), name, false, 0)
        if (account != OfflineStore.account.value) throw kotlinx.coroutines.CancellationException("Account changed")
        OfflineStore.db.runInTransaction {
            OfflineStore.saveFor(account, "/api/lists", existing + list)
            OfflineStore.saveFor(account, "/api/lists/${list.id}", ListDetail(list.id, name, false, 0, emptyList()))
            OfflineStore.dao.documents(account).filter { it.path.matches(Regex("/api/recipes/[^/]+/lists")) }.forEach { doc ->
                val memberships = Api.json.decodeFromString<List<ListMembership>>(doc.body)
                OfflineStore.saveFor(account, doc.path, memberships + ListMembership(list.id, name, false, false))
            }
            enqueue(account, "create-list", list.id, Api.json.encodeToString(ListCreate(name)),
                Api.json.encodeToString(existing.map { it.id }))
        }
        OfflineStore.schedule()
        list
            }
    }

    override suspend fun markBookRead(id: String) = setReadState(id, true)
    override suspend fun resetBookProgress(id: String) = setReadState(id, false)

    private suspend fun setReadState(id: String, finished: Boolean): BookReadState = withContext(Dispatchers.IO) {
        mutations.withLock {
        val account = OfflineStore.account.value
        val book = book(id)
        val reading = if (finished) (book.reading ?: ReadingState("recipes", 0.0, null, null, false))
            .copy(fraction = 1.0, finished = true) else null
        if (account != OfflineStore.account.value) throw kotlinx.coroutines.CancellationException("Account changed")
        OfflineStore.db.runInTransaction {
            OfflineStore.saveFor(account, "/api/books/$id", book.copy(reading = reading))
            OfflineStore.cachedFor<List<BookSummary>>(account, "/api/books")?.let { books ->
                OfflineStore.saveFor(account, "/api/books", books.map { if (it.id == id) it.copy(progress = reading?.fraction) else it })
            }
            OfflineStore.cachedFor<HomeData>(account, "/api/home")?.let { home ->
                OfflineStore.saveFor(account, "/api/home", home.copy(continue_reading = home.continue_reading.filterNot { it.id == id }))
            }
            OfflineStore.dao.supersede(account, "reading", id)
            enqueue(account, "read-state", id, finished.toString())
        }
        OfflineStore.schedule()
        BookReadState(book.recipe_count, reading)
            }
    }

    private fun enqueue(account: String, kind: String, target: String, body: String, baseline: String? = null) {
        val store = OfflineStore
        val first = store.dao.pending(account).firstOrNull { it.kind == kind && it.target == target }
        store.dao.supersede(account, kind, target)
        store.dao.put(Pending(UUID.randomUUID().toString(), account, kind, target, body, first?.baseline ?: baseline))
    }

    override suspend fun toggleFavourite(id: String): FavouriteState = withContext(Dispatchers.IO) {
        mutations.withLock {
        val recipe = recipe(id)
        val enabled = !recipe.is_favourite
        val memberships = recipeLists(id)
        val favourite = memberships.first { it.is_default }
        setMembership(favourite.id, id, enabled)
        FavouriteState(enabled)
            }
    }
    override suspend fun addToList(id: String, body: ListRecipeRef) = withContext(Dispatchers.IO) {
        mutations.withLock {
        setMembership(id, body.recipe_id, true)
            }
    }
    override suspend fun removeFromList(listId: String, recipeId: String) = withContext(Dispatchers.IO) {
        mutations.withLock {
        setMembership(listId, recipeId, false)
            }
    }

    private suspend fun setMembership(listId: String, recipeId: String, enabled: Boolean) {
        val account = OfflineStore.account.value
        val memberships = recipeLists(recipeId)
        val actualId = OfflineStore.dao.document(account, "/list-alias/$listId") ?: listId
        val member = memberships.first { it.id == listId || it.id == actualId }
        val recipe = recipe(recipeId)
        if (account != OfflineStore.account.value) throw kotlinx.coroutines.CancellationException("Account changed")
        OfflineStore.db.runInTransaction {
            OfflineStore.saveFor(account, "/api/recipes/$recipeId/lists", memberships.map {
                if (it.id == member.id) it.copy(contains = enabled) else it
            })
            if (member.is_default) {
                OfflineStore.saveFor(account, "/api/recipes/$recipeId", recipe.copy(is_favourite = enabled))
                OfflineStore.cachedFor<List<RecipeIndexEntry>>(account, "/api/books/${recipe.book_id}/recipe-index")?.let { entries ->
                    OfflineStore.saveFor(account, "/api/books/${recipe.book_id}/recipe-index", entries.map {
                        if (it.id == recipeId) it.copy(is_favourite = enabled) else it
                    })
                }
            }
            OfflineStore.cachedFor<ListDetail>(account, "/api/lists/$listId")?.let { list ->
                val summary = RecipeSummary(recipe.id, recipe.name, recipe.book_id, recipe.book_title,
                    recipe.book_author, recipe.keywords)
                val entries = list.recipes.filterNot { it.id == recipeId } + if (enabled) listOf(summary) else emptyList()
                OfflineStore.saveFor(account, "/api/lists/$listId", list.copy(recipes = entries, recipe_count = entries.size))
            }
            OfflineStore.cachedFor<List<ListSummary>>(account, "/api/lists")?.let { lists ->
                OfflineStore.saveFor(account, "/api/lists", lists.map {
                    if (it.id == listId) it.copy(recipe_count = (it.recipe_count +
                        if (enabled == member.contains) 0 else if (enabled) 1 else -1).coerceAtLeast(0)) else it
                })
            }
            enqueue(account, "membership", "$listId/$recipeId", enabled.toString())
        }
        OfflineStore.schedule()
    }

    override suspend fun updateReading(id: String, body: ReadingUpdate): ReadingState = withContext(Dispatchers.IO) {
        mutations.withLock {
            val account = OfflineStore.account.value
            val loaded = book(id)
            val entries = recipeIndex(id)
            if (account != OfflineStore.account.value) throw kotlinx.coroutines.CancellationException("Account changed")
            var result: ReadingState? = null
            OfflineStore.db.runInTransaction {
                val book = OfflineStore.cachedFor<BookDetail>(account, "/api/books/$id") ?: loaded
                val previous = book.reading
                val oldIndex = entries.indexOfFirst { it.id == previous?.anchor?.id }
                val newIndex = entries.indexOfFirst { it.id == body.recipe_id }
                val anchorIndex = maxOf(oldIndex, newIndex)
                val anchor = entries.getOrNull(anchorIndex)?.let { RecipeNeighbour(it.id, it.name) }
                val fraction = if (previous?.finished == true) 1.0 else
                    if (entries.isEmpty()) previous?.fraction ?: 0.0 else (anchorIndex + 1).toDouble() / entries.size
                val location = ReadingMerge.furthest(previous?.location, body.location)
                val state = ReadingState(body.mode, fraction, anchor, location, previous?.finished ?: false)
                OfflineStore.saveFor(account, "/api/books/$id", book.copy(reading = state, resume_recipe = anchor ?: book.resume_recipe))
                OfflineStore.cachedFor<List<BookSummary>>(account, "/api/books")?.let { books ->
                    OfflineStore.saveFor(account, "/api/books", books.map { if (it.id == id) it.copy(progress = fraction) else it })
                }
                OfflineStore.cachedFor<HomeData>(account, "/api/home")?.let { home ->
                    val reading = ContinueBook(id, book.title, book.author, body.mode, fraction, anchor?.id, book.has_cover)
                    OfflineStore.saveFor(account, "/api/home", home.copy(continue_reading =
                        if (state.finished || fraction >= 1.0) home.continue_reading.filterNot { it.id == id }
                        else listOf(reading) + home.continue_reading.filterNot { it.id == id }))
                }
                enqueue(account, "reading", id, Api.json.encodeToString(ReadingUpdate(body.mode, anchor?.id, location)),
                    Api.json.encodeToString(previous))
                result = state
            }
            OfflineStore.schedule()
            requireNotNull(result)
        }
    }

}

object ReadingMerge {
    fun furthest(a: String?, b: String?): String? {
        if (a == null) return b
        if (b == null) return a
        if (!a.startsWith("epubcfi(") || !b.startsWith("epubcfi(")) return b
        fun parts(value: String) = Regex("\\d+").findAll(value.replace(Regex("\\[[^]]*]"), ""))
            .map { it.value.toLong() }.toList()
        val left = parts(a)
        val right = parts(b)
        for (i in 0 until minOf(left.size, right.size)) {
            if (left[i] != right[i]) return if (left[i] > right[i]) a else b
        }
        return if (left.size > right.size) a else b
    }
}
