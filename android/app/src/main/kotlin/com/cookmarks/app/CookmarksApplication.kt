package com.cookmarks.app

import android.app.Application
import com.cookmarks.app.offline.OfflineStore
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import coil.Coil
import coil.ImageLoader
import com.cookmarks.app.api.Api
import com.cookmarks.app.ui.theme.ThemePref

class CookmarksApplication : Application() {
    override fun onCreate() {
        super.onCreate()
        OfflineStore.init(this)
        Api.init(this)
        CoroutineScope(SupervisorJob() + Dispatchers.IO).launch {
            try {
                val initialAccount = OfflineStore.account.value
                val me = Api.remote.me()
                if (OfflineStore.account.value == initialAccount && !OfflineStore.prefs.getBoolean("signed-out", false)) {
                    OfflineStore.activate(me.id)
                    Api.loggedIn.value = true
                    OfflineStore.save("/api/auth/me", me)
                }
            } catch (_: java.io.IOException) {
                // Downloaded content remains available when the server cannot be reached.
            } catch (_: retrofit2.HttpException) {
                // A new login is required for sync, but not for opening local downloads.
            }
        }
        ThemePref.init(this)
        Coil.setImageLoader(
            ImageLoader.Builder(this).okHttpClient(Api.client).build()
        )
    }
}
