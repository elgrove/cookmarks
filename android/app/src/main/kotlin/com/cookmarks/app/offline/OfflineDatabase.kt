package com.cookmarks.app.offline

import androidx.room.Dao
import androidx.room.Database
import androidx.room.Entity
import androidx.room.Insert
import androidx.room.Index
import androidx.room.OnConflictStrategy
import androidx.room.PrimaryKey
import androidx.room.Query
import androidx.room.RoomDatabase
import kotlinx.coroutines.flow.Flow

@Entity(tableName = "documents", primaryKeys = ["account", "path"])
data class Document(val account: String, val path: String, val body: String)

@Entity(tableName = "downloads", primaryKeys = ["account", "bookId"])
data class Download(
    val account: String, val bookId: String, val title: String,
    val state: String = "queued", val progress: Int = 0, val bytes: Long = 0,
    val error: String? = null,
    val automatic: Boolean = false,
)

@Entity(tableName = "pending", indices = [Index(value = ["id"], unique = true)])
data class Pending(
    val id: String, val account: String, val kind: String,
    val target: String, val body: String, val baseline: String? = null,
    val created: Long = System.currentTimeMillis(),
    @PrimaryKey(autoGenerate = true) val sequence: Long = 0,
)

@Dao
interface OfflineDao {
    @Query("SELECT body FROM documents WHERE account=:account AND path=:path")
    fun document(account: String, path: String): String?
    @Query("DELETE FROM documents WHERE account=:account AND path=:path")
    fun removeDocument(account: String, path: String)
    @Insert(onConflict = OnConflictStrategy.REPLACE) fun put(document: Document)
    @Query("SELECT * FROM documents WHERE account=:account") fun documents(account: String): List<Document>
    @Query("SELECT * FROM downloads WHERE account=:account ORDER BY title")
    fun downloads(account: String): List<Download>
    @Query("SELECT * FROM downloads WHERE account=:account ORDER BY title")
    fun watchDownloads(account: String): Flow<List<Download>>
    @Query("SELECT * FROM downloads WHERE account=:account AND bookId=:bookId")
    fun download(account: String, bookId: String): Download?
    @Insert(onConflict = OnConflictStrategy.REPLACE) fun put(download: Download)
    @Query("DELETE FROM downloads WHERE account=:account AND bookId=:bookId")
    fun removeDownload(account: String, bookId: String)
    @Insert(onConflict = OnConflictStrategy.REPLACE) fun put(pending: Pending)
    @Query("SELECT count(*) FROM pending WHERE account=:account")
    fun watchPendingCount(account: String): Flow<Int>
    @Query("SELECT * FROM pending WHERE account=:account ORDER BY sequence")
    fun pending(account: String): List<Pending>
    @Query("DELETE FROM pending WHERE id=:id") fun acknowledge(id: String)
    @Query("DELETE FROM pending WHERE account=:account AND kind=:kind AND target=:target")
    fun supersede(account: String, kind: String, target: String)
}

@Database(entities = [Document::class, Download::class, Pending::class], version = 1, exportSchema = false)
abstract class OfflineDatabase : RoomDatabase() {
    abstract fun data(): OfflineDao
}
