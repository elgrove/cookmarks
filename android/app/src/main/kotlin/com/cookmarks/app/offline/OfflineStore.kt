package com.cookmarks.app.offline

import android.content.Context
import android.content.SharedPreferences
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.Network
import android.net.NetworkRequest
import androidx.room.Room
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import com.cookmarks.app.api.Api
import java.io.File
import java.security.MessageDigest
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.encodeToString

object OfflineStore {
    lateinit var context: Context
        private set
    lateinit var db: OfflineDatabase
        private set
    lateinit var prefs: SharedPreferences
        private set
    val account = MutableStateFlow("")
    val revision = MutableStateFlow(0)
    val settingsVersion = MutableStateFlow(0)
    val dao get() = db.data()
    val autoDownload get() = prefs.getBoolean("auto-download", true)
    val connection get() = prefs.getString("download-connection", "wifi") ?: "wifi"
    val twoPages get() = prefs.getBoolean("two-pages", true)

    fun init(context: Context) {
        this.context = context.applicationContext
        prefs = context.getSharedPreferences("offline-settings", Context.MODE_PRIVATE)
        account.value = prefs.getString("account", "") ?: ""
        db = Room.databaseBuilder(context, OfflineDatabase::class.java, "offline.db").build()
        val constraints = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()
        context.getSystemService(ConnectivityManager::class.java).registerNetworkCallback(
            NetworkRequest.Builder().addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET).build(),
            object : ConnectivityManager.NetworkCallback() {
                override fun onAvailable(network: Network) { schedule(resetBackoff = true) }
                override fun onLost(network: Network) { schedule() }
            },
        )
        WorkManager.getInstance(context).enqueueUniquePeriodicWork(
            "offline-refresh", ExistingPeriodicWorkPolicy.KEEP,
            PeriodicWorkRequestBuilder<OfflineWorker>(15, TimeUnit.MINUTES)
                .setConstraints(constraints).build(),
        )
    }

    fun activate(id: String) {
        if (account.value != id) {
            WorkManager.getInstance(context).cancelUniqueWork("offline-now")
            account.value = id
        }
        prefs.edit().putString("account", id).putBoolean("signed-out", false).apply()
        schedule(resetBackoff = true, refresh = true)
    }

    fun signOut() {
        prefs.edit().putBoolean("signed-out", true).apply()
        WorkManager.getInstance(context).cancelUniqueWork("offline-now")
        account.value = ""
    }

    fun canOpenOffline() = account.value.isNotEmpty() && !prefs.getBoolean("signed-out", false)

    fun setting(key: String, value: Boolean) {
        prefs.edit().putBoolean(key, value).apply()
        settingsVersion.value++
        schedule(resetBackoff = true, refresh = true)
    }

    fun connection(value: String) {
        require(value in setOf("wifi", "mobile", "both"))
        prefs.edit().putString("download-connection", value).apply()
        settingsVersion.value++
        schedule(resetBackoff = true, refresh = true)
    }

    private val scheduler = CoroutineScope(SupervisorJob() + Dispatchers.Default)

    fun schedule(resetBackoff: Boolean = false, refresh: Boolean = false) {
        if (account.value.isEmpty()) return
        // Enqueue off the calling thread: schedule() runs on the main looper from the
        // network callback, and querying WorkManager state there risks an ANR.
        scheduler.launch {
            val manager = WorkManager.getInstance(context)
            val running = if (resetBackoff) runCatching {
                manager.getWorkInfosForUniqueWork("offline-now").get().any { it.state == androidx.work.WorkInfo.State.RUNNING }
            }.getOrDefault(true) else true
            manager.enqueueUniqueWork(
                "offline-now", if (!running) ExistingWorkPolicy.REPLACE
                else if (refresh || resetBackoff) ExistingWorkPolicy.APPEND_OR_REPLACE else ExistingWorkPolicy.KEEP,
                OneTimeWorkRequestBuilder<OfflineWorker>()
                    .setInputData(androidx.work.workDataOf("refresh" to (refresh || resetBackoff)))
                    .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                    .setBackoffCriteria(androidx.work.BackoffPolicy.EXPONENTIAL, 20, TimeUnit.SECONDS)
                    .build(),
            )
        }
    }

    fun connectionAllowed(): Boolean {
        val manager = context.getSystemService(ConnectivityManager::class.java)
        val active = manager.getNetworkCapabilities(manager.activeNetwork)
        if (active?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) == true) {
            return DownloadPolicy.permits(connection, wifi = true, mobile = false)
        }
        if (active?.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) == true) {
            return DownloadPolicy.permits(connection, wifi = false, mobile = true)
        }
        val capabilities = manager.allNetworks.mapNotNull(manager::getNetworkCapabilities)
            .filter { it.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) &&
                it.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED) &&
                !it.hasTransport(NetworkCapabilities.TRANSPORT_VPN) }
        val wifi = capabilities.any { it.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) }
        return DownloadPolicy.permits(connection, wifi,
            !wifi && capabilities.any { it.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) })
    }

    fun directory(id: String = account.value): File {
        require(id.matches(Regex("[a-zA-Z0-9_-]+")))
        return File(context.filesDir, "offline/$id").apply { mkdirs() }
    }

    fun binaryFile(path: String, id: String = account.value): File {
        val key = MessageDigest.getInstance("SHA-256").digest(path.toByteArray())
            .joinToString("") { "%02x".format(it) }
        return File(directory(id), key)
    }

    fun imageUrl(path: String): String {
        if (account.value.isNotEmpty()) {
            val file = binaryFile(path)
            if (file.isFile) return file.toURI().toString()
        }
        return "${Api.serverUrl}$path"
    }

    suspend fun requestDownload(bookId: String, title: String) = withContext(Dispatchers.IO) {
        val id = account.value
        if (id.isEmpty()) return@withContext
        val old = dao.download(id, bookId)
        if (old?.state == "ready") return@withContext
        dao.put(Download(id, bookId, title))
        prefs.edit().remove("removed-$id-$bookId").apply()
        schedule(resetBackoff = true)
    }

    suspend fun cancelDownload(bookId: String, remove: Boolean = false) = withContext(Dispatchers.IO) {
        val id = account.value
        val old = dao.download(id, bookId) ?: return@withContext
        prefs.edit().putBoolean("removed-$id-$bookId", true).apply()
        if (remove) {
            binaryFile("/api/books/$bookId/file", id).delete()
            val indexPath = "/api/books/$bookId/recipe-index"
            val recipes = dao.document(id, indexPath)?.let {
                Api.json.decodeFromString<List<com.cookmarks.app.api.RecipeIndexEntry>>(it)
            }.orEmpty()
            recipes.forEach { recipe ->
                binaryFile("/api/recipes/${recipe.id}/image/thumbnail", id).delete()
                dao.removeDocument(id, "/api/recipes/${recipe.id}")
                dao.removeDocument(id, "/api/recipes/${recipe.id}/lists")
            }
            dao.removeDocument(id, indexPath)
            dao.removeDownload(id, bookId)
        } else dao.put(old.copy(state = "cancelled", error = null))
    }

    inline fun <reified T> cached(path: String): T? = cachedFor(account.value, path)

    inline fun <reified T> cachedFor(owner: String, path: String): T? =
        if (owner.isEmpty()) null else dao.document(owner, path)?.let { Api.json.decodeFromString<T>(it) }

    inline fun <reified T> save(path: String, value: T) = saveFor(account.value, path, value)

    inline fun <reified T> saveFor(owner: String, path: String, value: T) {
        if (owner.isNotEmpty()) dao.put(Document(owner, path, Api.json.encodeToString(value)))
    }

}
