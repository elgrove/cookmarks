package com.cookmarks.app.offline

/** Download transport is independent of VPN routing and of metered Wi-Fi status. */
object DownloadPolicy {
    fun permits(policy: String, wifi: Boolean, mobile: Boolean): Boolean = when (policy) {
        "both" -> wifi || mobile
        "mobile" -> mobile
        else -> wifi
    }
}
