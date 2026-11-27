package com.cookmarks.app.ui.downloads

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.cookmarks.app.api.Api
import com.cookmarks.app.offline.Download
import com.cookmarks.app.offline.OfflineStore
import com.cookmarks.app.ui.theme.CmTheme
import kotlinx.coroutines.launch
import kotlinx.coroutines.Dispatchers

@Composable
fun DownloadsScreen(onBack: () -> Unit, onOpenBook: (String) -> Unit, onSettings: () -> Unit) {
    val scope = rememberCoroutineScope()
    val account by OfflineStore.account.collectAsState()
    val downloads by remember(account) { OfflineStore.dao.watchDownloads(account) }.collectAsState(initial = emptyList())
    val needsLogin by Api.needsLogin.collectAsState()
    val pending by remember(account) { OfflineStore.dao.watchPendingCount(account) }.collectAsState(initial = 0)
    var removing by remember { mutableStateOf<Download?>(null) }
    Column(Modifier.fillMaxSize()) {
        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
            IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back") }
            Text("Downloads", style = MaterialTheme.typography.headlineMedium, modifier = Modifier.weight(1f))
            IconButton(onClick = onSettings) { Icon(Icons.Filled.Settings, "Settings") }
        }
        HorizontalDivider(color = CmTheme.colors.line)
        if (needsLogin) {
            TextButton(onClick = { Api.loggedIn.value = false }) { Text("Sign in again to sync. Your downloads are available.") }
        }
        if (pending > 0) Text("$pending changes waiting to sync", modifier = Modifier.padding(horizontal = 20.dp, vertical = 8.dp), color = CmTheme.colors.muted)
        if (downloads.isEmpty()) Text(
            "No downloaded books. Download a book from its book page, or add it to your reading queue.",
            modifier = Modifier.padding(20.dp),
        )
        LazyColumn {
            items(downloads, key = { it.bookId }) { download ->
                Column(Modifier.fillMaxWidth().padding(20.dp)) {
                    Text(download.title, style = MaterialTheme.typography.titleLarge)
                    Text(when (download.state) {
                        "ready" -> "Available offline · ${download.bytes / (1024 * 1024)} MB"
                        "paused" -> "Automatic downloads are off"
                        "waiting" -> download.error ?: "Waiting for the selected connection"
                        "downloading" -> "Downloading · ${download.progress}% · ${download.bytes / (1024 * 1024)} MB"
                        "failed" -> download.error ?: "Download failed"
                        "cancelled" -> "Download cancelled"
                        else -> "Queued for download"
                    }, color = CmTheme.colors.muted, modifier = Modifier.padding(vertical = 8.dp))
                    if (download.state == "downloading") LinearProgressIndicator(
                        progress = { download.progress / 100f }, modifier = Modifier.fillMaxWidth(),
                    )
                    Row {
                        if (download.state == "ready") TextButton(onClick = { onOpenBook(download.bookId) }) { Text("Open book") }
                        if (download.state in setOf("failed", "cancelled", "paused")) {
                            TextButton(onClick = { scope.launch { OfflineStore.requestDownload(download.bookId, download.title) } }) { Text("Retry") }
                        }
                        if (download.state in setOf("queued", "downloading", "waiting", "paused")) {
                            TextButton(onClick = { scope.launch { OfflineStore.cancelDownload(download.bookId) } }) { Text("Cancel") }
                        }
                        TextButton(onClick = { removing = download }) { Text("Remove download") }
                    }
                }
                HorizontalDivider(color = CmTheme.colors.line)
            }
        }
    }
    removing?.let { download ->
        AlertDialog(
            onDismissRequest = { removing = null },
            title = { Text("Remove downloaded book?") },
            text = { Text("Remove ${download.title} from this device. The book stays in your library.") },
            confirmButton = { TextButton(onClick = {
                scope.launch { OfflineStore.cancelDownload(download.bookId, remove = true) }
                removing = null
            }) { Text("Remove") } },
            dismissButton = { TextButton(onClick = { removing = null }) { Text("Keep") } },
        )
    }
}

@Composable
fun DownloadSettings() {
    val scope = rememberCoroutineScope()
    val revision by OfflineStore.settingsVersion.collectAsState()
    Column(Modifier.fillMaxWidth().padding(20.dp)) {
        Text("Downloads", style = MaterialTheme.typography.titleLarge)
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Download reading queue automatically", modifier = Modifier.weight(1f))
            Switch(checked = remember(revision) { OfflineStore.autoDownload },
                onCheckedChange = { checked -> scope.launch(Dispatchers.IO) { OfflineStore.setting("auto-download", checked) } })
        }
        Text("Download using", style = MaterialTheme.typography.labelLarge)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf("wifi" to "Wi-Fi", "mobile" to "Mobile", "both" to "Both").forEach { (value, label) ->
                androidx.compose.material3.FilterChip(
                    selected = remember(revision) { OfflineStore.connection } == value,
                    onClick = { scope.launch(Dispatchers.IO) { OfflineStore.connection(value) } }, label = { Text(label) },
                )
            }
        }
        Text("Downloaded books stay on this device until you remove them.", color = CmTheme.colors.muted)
    }
}

@Composable
fun BookDownloadAction(bookId: String, title: String) {
    val scope = rememberCoroutineScope()
    val account by OfflineStore.account.collectAsState()
    val downloads by remember(account) { OfflineStore.dao.watchDownloads(account) }.collectAsState(initial = emptyList())
    val state = downloads.firstOrNull { it.bookId == bookId }
    TextButton(
        modifier = Modifier.padding(horizontal = 12.dp),
        onClick = { scope.launch { OfflineStore.requestDownload(bookId, title) } },
        enabled = state?.state !in setOf("ready", "queued", "downloading", "waiting"),
    ) {
        Text(when (state?.state) {
            "ready" -> "Available offline"
            "queued", "downloading" -> "Downloading…"
            "waiting" -> "Waiting for the selected connection"
            "failed", "cancelled" -> "Retry download"
            else -> "Download for offline use"
        })
    }
}
