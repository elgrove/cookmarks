package com.cookmarks.app.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import com.cookmarks.app.offline.OfflineStore
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import coil.compose.AsyncImage
import com.cookmarks.app.api.Api
import com.cookmarks.app.ui.components.CoverPlate
import com.cookmarks.app.ui.components.Loaded
import com.cookmarks.app.ui.components.rememberLoad
import com.cookmarks.app.ui.theme.CmTheme

@Composable
fun HomeScreen(
    onOpenBook: (String) -> Unit,
    onOpenRecipe: (String) -> Unit,
    onDeck: () -> Unit,
    onQueue: () -> Unit,
    onAccount: () -> Unit,
) {
    var tick by remember { mutableIntStateOf(0) }
    val revision by OfflineStore.revision.collectAsState()
    val state by rememberLoad(tick, revision) { Api.service.home() }
    val colours = CmTheme.colors
    Loaded(state, onRetry = { tick++ }) { home ->
        LazyColumn(contentPadding = PaddingValues(20.dp), modifier = Modifier.fillMaxSize()) {
            item {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("COOKMARKS", style = MaterialTheme.typography.titleLarge, modifier = Modifier.weight(1f))
                    IconButton(onClick = onAccount) { Icon(Icons.Filled.Settings, "Settings") }
                }
                Text("Continue reading", style = MaterialTheme.typography.headlineMedium)
            }
            if (home.continue_reading.isEmpty()) {
                item { Text("Open a book to start reading.", modifier = Modifier.padding(vertical = 16.dp)) }
            }
            home.continue_reading.forEach { book ->
                item(key = book.id) {
                    HomeBookRow(book.id, book.title, book.author, book.has_cover,
                        "${(book.fraction * 100).toInt()}% read", onOpenBook)
                }
            }
            item {
                Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                    Text("Find a dish", style = MaterialTheme.typography.titleLarge, modifier = Modifier.weight(1f))
                    OutlinedButton(onClick = onDeck, modifier = Modifier.semantics { contentDescription = "Open random recipe deck" }) { Text("⇆", modifier = Modifier.padding(horizontal = 12.dp)) }
                }
            }
            home.book_of_the_day?.let { book ->
                item {
                    HomeHeading("Book of the day")
                    HomeBookRow(book.id, book.title, book.author, book.has_cover, "${book.recipe_count} recipes", onOpenBook)
                }
            }
            item {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Up next", style = MaterialTheme.typography.titleLarge, modifier = Modifier.weight(1f))
                    TextButton(onClick = onQueue) { Text("View queue") }
                }
            }
            home.up_next.take(2).forEach { book ->
                item { HomeBookRow(book.id, book.title, book.author, book.has_cover, "", onOpenBook) }
            }
            if (home.recently_read.isNotEmpty()) item { HomeHeading("Recently viewed") }
            home.recently_read.forEach { recipe ->
                item {
                    Column(Modifier.fillMaxWidth().clickable(role = Role.Button) { onOpenRecipe(recipe.id) }.padding(vertical = 12.dp)) {
                        Text(recipe.name, style = MaterialTheme.typography.titleMedium)
                        Text(cleanTitle(recipe.book_title), style = MaterialTheme.typography.bodySmall, color = colours.muted)
                    }
                }
            }
        }
    }
}

@Composable
private fun HomeHeading(title: String) {
    Text(title, style = MaterialTheme.typography.titleLarge, modifier = Modifier.padding(top = 20.dp, bottom = 4.dp))
}

@Composable
private fun HomeBookRow(id: String, title: String, author: String, hasCover: Boolean, detail: String, onOpen: (String) -> Unit) {
    Row(
        modifier = Modifier.fillMaxWidth().clickable(role = Role.Button, onClickLabel = "Open $title") { onOpen(id) }.padding(vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        if (hasCover) AsyncImage(Api.bookCoverThumbnailUrl(id), null, contentScale = ContentScale.Crop, modifier = Modifier.size(64.dp, 90.dp))
        else CoverPlate(cleanTitle(title), Modifier.size(64.dp, 90.dp))
        Column(Modifier.weight(1f)) {
            Text(cleanTitle(title), style = MaterialTheme.typography.titleLarge, maxLines = 2, overflow = TextOverflow.Ellipsis)
            Text(author, style = MaterialTheme.typography.bodyMedium, color = CmTheme.colors.muted)
            if (detail.isNotEmpty()) Text(detail, style = MaterialTheme.typography.bodySmall, color = CmTheme.colors.clay, modifier = Modifier.padding(top = 4.dp))
        }
    }
}
