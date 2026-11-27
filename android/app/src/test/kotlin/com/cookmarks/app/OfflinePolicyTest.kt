package com.cookmarks.app

import com.cookmarks.app.offline.DownloadPolicy
import com.cookmarks.app.offline.ReadingMerge
import org.junit.Assert.*
import org.junit.Test

class OfflinePolicyTest {
    @Test fun wifi_default_does_not_download_over_mobile() {
        assertFalse(DownloadPolicy.permits("wifi", wifi = false, mobile = true))
        assertTrue(DownloadPolicy.permits("wifi", wifi = true, mobile = false))
    }
    @Test fun mobile_only_does_not_download_over_wifi() {
        assertFalse(DownloadPolicy.permits("mobile", wifi = true, mobile = false))
        assertTrue(DownloadPolicy.permits("mobile", wifi = false, mobile = true))
    }
    @Test fun both_accepts_either_connection_but_not_flight_mode() {
        assertTrue(DownloadPolicy.permits("both", wifi = true, mobile = false))
        assertTrue(DownloadPolicy.permits("both", wifi = false, mobile = true))
        assertFalse(DownloadPolicy.permits("both", wifi = false, mobile = false))
    }
    @Test fun reading_backwards_does_not_lose_furthest_location() {
        assertEquals("epubcfi(/6/10!/4/2:20)", ReadingMerge.furthest("epubcfi(/6/10!/4/2:20)", "epubcfi(/6/2!/4/2:80)"))
        assertEquals("epubcfi(/6/2!/4/2:20)", ReadingMerge.furthest("epubcfi(/6/2!/4/2:8)", "epubcfi(/6/2!/4/2:20)"))
    }
    @Test fun cfi_ids_do_not_change_location_order() {
        assertEquals("epubcfi(/6/4[chapter99]!/4/2:8)", ReadingMerge.furthest("epubcfi(/6/4[chapter99]!/4/2:8)", "epubcfi(/6/2[chapter999]!/4/2:20)"))
        assertNull(ReadingMerge.furthest(null, null))
    }
}
