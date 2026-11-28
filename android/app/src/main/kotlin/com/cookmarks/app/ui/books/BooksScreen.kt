package com.cookmarks.app.ui.books

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Settings
import com.cookmarks.app.ui.components.DownloadIcon
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import com.cookmarks.app.offline.OfflineStore
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.Alignment
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import coil.compose.AsyncImage
import com.cookmarks.app.api.Api
import com.cookmarks.app.api.BookSummary
import com.cookmarks.app.ui.cleanTitle
import com.cookmarks.app.ui.components.CoverPlate
import com.cookmarks.app.ui.components.Loaded
import com.cookmarks.app.ui.components.MonoLabel
import com.cookmarks.app.ui.components.rememberLoad
import com.cookmarks.app.ui.theme.CmTheme

@Composable
fun BooksScreen(onOpenBook: (String) -> Unit, onOpenAdmin: () -> Unit, onOpenQueue: () -> Unit, onDownloads: () -> Unit) {
    val colors = CmTheme.colors
    var tick by remember { mutableIntStateOf(0) }
    val revision by OfflineStore.revision.collectAsState()
    val state by rememberLoad(tick, revision) { Api.service.books() }
    val queueState by rememberLoad(tick) { Api.service.readingQueue() }
    var query by rememberSaveable { mutableStateOf("") }
    var sort by rememberSaveable { mutableStateOf(BookSort.ADDED) }

    var listView by rememberSaveable { mutableStateOf(false) }
    var inProgress by rememberSaveable { mutableStateOf(false) }

    Loaded(state, onRetry = { tick++ }) { books ->
        val queue = queueState?.getOrNull().orEmpty().reversed().map { it.id }
        val shown = arrangeBooks(books, query, sort, queue).filter { book ->
            !inProgress || (book.progress != null && book.progress > 0 && book.progress < 1)
        }
        BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
            val horizontalPadding = 20.dp
            val spacing = 16.dp
            val columns = if (listView) {
                1
            } else {
                ((maxWidth - horizontalPadding * 2 + spacing) / (160.dp + spacing))
                    .toInt().coerceIn(1, 4)
            }
            LazyVerticalGrid(
                columns = GridCells.Fixed(columns),
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(horizontal = horizontalPadding, vertical = 16.dp),
                horizontalArrangement = Arrangement.spacedBy(spacing),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                item(span = { GridItemSpan(maxLineSpan) }) {
                    Column {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier.fillMaxWidth().padding(bottom = 12.dp),
                        ) {
                            Text(
                                text = "Books",
                                style = MaterialTheme.typography.displaySmall,
                                color = colors.ink,
                                modifier = Modifier.weight(1f),
                            )
                            IconButton(onClick = onDownloads) {
                                Icon(DownloadIcon, contentDescription = "Downloads", tint = colors.muted)
                            }
                            IconButton(onClick = onOpenAdmin) {
                                Icon(
                                    imageVector = Icons.Filled.Settings,
                                    contentDescription = "Settings",
                                    tint = colors.muted,
                                )
                            }
                        }
                        OutlinedTextField(
                            value = query,
                            onValueChange = { query = it },
                            placeholder = { Text("Filter by title or author") },
                            singleLine = true,
                            colors = OutlinedTextFieldDefaults.colors(
                                focusedBorderColor = colors.clay,
                                unfocusedBorderColor = colors.lineStrong,
                                cursorColor = colors.clay,
                            ),
                            modifier = Modifier.fillMaxWidth(),
                        )
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            androidx.compose.material3.FilterChip(selected = inProgress, onClick = { inProgress = !inProgress }, label = { Text("In progress") })
                            androidx.compose.material3.TextButton(onClick = { listView = !listView }) { Text(if (listView) "Grid" else "List") }
                            androidx.compose.material3.TextButton(onClick = onOpenQueue) { Text("Queue") }
                        }
                        Row(
                            horizontalArrangement = Arrangement.spacedBy(20.dp),
                            modifier = Modifier.padding(top = 12.dp),
                        ) {
                            BookSort.entries.forEach { option ->
                                val isSelected = option == sort
                                MonoLabel(
                                    text = option.label,
                                    colour = if (isSelected) colors.clay else colors.faint,
                                    modifier = Modifier
                                        .clickable(
                                            role = Role.RadioButton,
                                            onClickLabel = "Sort by ${option.label}",
                                        ) { sort = option }
                                        .semantics {
                                            selected = isSelected
                                        },
                                )
                            }
                        }
                    }
                }
                if (sort == BookSort.QUEUE && shown.isEmpty()) {
                    item(span = { GridItemSpan(maxLineSpan) }) {
                        Text(
                            text = "Nothing queued yet.",
                            style = MaterialTheme.typography.bodyMedium,
                            color = colors.muted,
                            modifier = Modifier.padding(vertical = 20.dp),
                        )
                    }
                }
                items(shown, key = { it.id }) { book ->
                    if (listView) {
                        Row(Modifier.fillMaxWidth().clickable(role = Role.Button) { onOpenBook(book.id) }.padding(vertical = 8.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                            AsyncImage(Api.bookCoverThumbnailUrl(book.id), null, contentScale = ContentScale.Crop, modifier = Modifier.height(84.dp).aspectRatio(0.72f))
                            Column(Modifier.weight(1f)) {
                                Text(cleanTitle(book.title), style = MaterialTheme.typography.titleMedium)
                                Text(book.author, style = MaterialTheme.typography.bodyMedium, color = colors.muted)
                                Text("${book.recipe_count} recipes", style = MaterialTheme.typography.bodySmall, color = colors.muted)
                            }
                        }
                    } else BookCard(book, onClick = { onOpenBook(book.id) })
                }
            }
        }
    }
}

@Composable
private fun BookCard(book: BookSummary, onClick: () -> Unit) {
    val colors = CmTheme.colors
    Column(
        modifier = Modifier.clickable(
            role = Role.Button,
            onClickLabel = "Open ${cleanTitle(book.title)}",
            onClick = onClick,
        ),
    ) {
        Box(modifier = Modifier.fillMaxWidth().aspectRatio(0.72f)) {
            if (book.has_cover) {
                AsyncImage(
                    model = Api.bookCoverThumbnailUrl(book.id),
                    contentDescription = null,
                    contentScale = ContentScale.Crop,
                    modifier = Modifier.fillMaxSize(),
                )
            } else {
                CoverPlate(cleanTitle(book.title), modifier = Modifier.fillMaxSize())
            }
        }
        if (book.progress != null) {
            Box(
                modifier = Modifier
                    .fillMaxWidth(book.progress.toFloat().coerceIn(0f, 1f))
                    .height(2.dp)
                    .background(colors.clay),
            )
        }
        Text(
            text = cleanTitle(book.title),
            style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold),
            color = colors.ink,
            maxLines = 2,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.padding(top = 8.dp),
        )
        MonoLabel(book.author, modifier = Modifier.padding(top = 2.dp))
    }
}
