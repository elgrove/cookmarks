package com.cookmarks.app.api

import com.cookmarks.app.offline.OfflineStore
import com.cookmarks.app.offline.OfflineService
import android.content.Context
import android.content.SharedPreferences
import com.cookmarks.app.BuildConfig
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.serialization.json.Json
import okhttp3.Cache
import okhttp3.Cookie
import okhttp3.CookieJar
import okhttp3.HttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory

const val SESSION_COOKIE = "cm_session"

class SessionCookieJar(private val prefs: SharedPreferences) : CookieJar {
    override fun saveFromResponse(url: HttpUrl, cookies: List<Cookie>) {
        cookies.firstOrNull { it.name == SESSION_COOKIE }?.let {
            prefs.edit()
                .putString("value", it.value)
                .putLong("expires", it.expiresAt)
                .apply()
        }
    }

    override fun loadForRequest(url: HttpUrl): List<Cookie> {
        val value = prefs.getString("value", null) ?: return emptyList()
        if (prefs.getLong("expires", 0) < System.currentTimeMillis()) return emptyList()
        return listOf(
            Cookie.Builder().name(SESSION_COOKIE).value(value).domain(url.host).build()
        )
    }

    fun hasSession(): Boolean =
        prefs.getString("value", null) != null &&
            prefs.getLong("expires", 0) >= System.currentTimeMillis()

    fun clear() = prefs.edit().clear().apply()
}

object Api {
    val json = Json {
        ignoreUnknownKeys = true
        encodeDefaults = true
    }

    val loggedIn = MutableStateFlow(false)
    val needsLogin = MutableStateFlow(false)
    var serverUrl: String = BuildConfig.BASE_URL
        private set

    lateinit var remote: CookmarksService
        private set

    lateinit var cookieJar: SessionCookieJar
        private set

    lateinit var client: OkHttpClient
        private set

    lateinit var service: CookmarksService
        private set

    fun init(context: Context, baseUrl: String = BuildConfig.BASE_URL) {
        serverUrl = baseUrl.trimEnd('/')
        cookieJar = SessionCookieJar(context.getSharedPreferences("session", Context.MODE_PRIVATE))
        client = OkHttpClient.Builder()
            .connectTimeout(8, java.util.concurrent.TimeUnit.SECONDS)
            .cache(Cache(context.cacheDir.resolve("http"), 20L * 1024 * 1024))
            .cookieJar(cookieJar)
            .addInterceptor { chain ->
                val response = chain.proceed(chain.request())
                val isLogin = chain.request().url.encodedPath.endsWith("/auth/login")
                if (response.code == 401 && !isLogin) {
                    cookieJar.clear()
                    needsLogin.value = true
                    if (!OfflineStore.canOpenOffline()) loggedIn.value = false
                }
                response
            }
            .build()
        remote = Retrofit.Builder()
            .baseUrl(baseUrl.trimEnd('/') + "/")
            .client(client)
            .addConverterFactory(json.asConverterFactory("application/json".toMediaType()))
            .build()
            .create(CookmarksService::class.java)
        service = OfflineService(remote)
        loggedIn.value = cookieJar.hasSession() || OfflineStore.canOpenOffline()
    }

    fun bookCoverUrl(bookId: String): String = OfflineStore.imageUrl("/api/books/$bookId/cover/thumbnail")
    fun bookCoverThumbnailUrl(bookId: String): String = OfflineStore.imageUrl("/api/books/$bookId/cover/thumbnail")

    fun recipeImageUrl(recipeId: String): String = OfflineStore.imageUrl("/api/recipes/$recipeId/image/thumbnail")
    fun recipeImageThumbnailUrl(recipeId: String): String = OfflineStore.imageUrl("/api/recipes/$recipeId/image/thumbnail")
}
