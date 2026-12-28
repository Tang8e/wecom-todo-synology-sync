package com.example.wecomcapture

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/**
 * 手机端 SQLite 持久化（完全关系化，Android 原生 SQLiteOpenHelper）。
 * 单文件 filesDir/local.db：全部字段存为真实关系列，不使用 JSON 文本列。
 * 表：captured / todos / manual_pending / done_changes / notify_times /
 *     handled_marks / deepseek_sent / triage_log，均带主键与索引。
 * 保持 LocalStore 原有 readArray/writeArray/readObject/writeObject 接口不变。
 */
class LocalDb(ctx: Context) : SQLiteOpenHelper(ctx, DB_NAME, null, DB_VERSION) {
    companion object {
        const val DB_NAME = "local.db"
        const val DB_VERSION = 2
        private val LEGACY_FILES = arrayOf(
            "captured.json", "todos.json", "done_changes.json", "manual_pending.json",
            "notify_times.json", "handled_marks.json", "deepseek_sent.json", "triage_log.txt"
        )
        private val CAPTURED_COLS = arrayOf(
            "id", "channel", "channel_class", "text", "source_hint", "sender_hint",
            "time", "date", "triaged", "mark", "content_mark", "uploaded",
            "capture_time", "notify_time"
        )
        private val TODO_COLS = arrayOf(
            "id", "mark", "content_mark", "source_msg_id", "text", "source",
            "time", "date", "due_time", "done", "deleted", "deleted_at",
            "pre_delete_done", "updated_at", "origin"
        )
        private val CAP_BOOL = setOf("triaged", "uploaded")
        private val TODO_BOOL = setOf("done", "deleted", "pre_delete_done")
    }

    private val filesDir: File = ctx.filesDir

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("CREATE TABLE IF NOT EXISTS captured (" +
            "id TEXT PRIMARY KEY, channel TEXT NOT NULL DEFAULT '', channel_class TEXT NOT NULL DEFAULT '', " +
            "text TEXT NOT NULL DEFAULT '', source_hint TEXT NOT NULL DEFAULT '', sender_hint TEXT NOT NULL DEFAULT '', " +
            "time TEXT NOT NULL DEFAULT '', date TEXT NOT NULL DEFAULT '', triaged INTEGER NOT NULL DEFAULT 0, " +
            "mark TEXT NOT NULL DEFAULT '', content_mark TEXT NOT NULL DEFAULT '', uploaded INTEGER NOT NULL DEFAULT 0, " +
            "capture_time TEXT NOT NULL DEFAULT '', notify_time TEXT NOT NULL DEFAULT '')")
        db.execSQL("CREATE INDEX IF NOT EXISTS idx_cap_mark ON captured(mark)")
        db.execSQL("CREATE INDEX IF NOT EXISTS idx_cap_time ON captured(time)")
        db.execSQL("CREATE TABLE IF NOT EXISTS todos (" +
            "mark TEXT PRIMARY KEY, id TEXT NOT NULL DEFAULT '', content_mark TEXT NOT NULL DEFAULT '', " +
            "source_msg_id TEXT NOT NULL DEFAULT '', text TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT '', " +
            "time TEXT NOT NULL DEFAULT '', date TEXT NOT NULL DEFAULT '', due_time TEXT NOT NULL DEFAULT '', " +
            "done INTEGER NOT NULL DEFAULT 0, deleted INTEGER NOT NULL DEFAULT 0, deleted_at TEXT NOT NULL DEFAULT '', " +
            "pre_delete_done INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL DEFAULT '', origin TEXT NOT NULL DEFAULT '')")
        db.execSQL("CREATE INDEX IF NOT EXISTS idx_todo_state ON todos(done, deleted, due_time, time)")
        db.execSQL("CREATE TABLE IF NOT EXISTS manual_pending (" +
            "mark TEXT PRIMARY KEY, id TEXT NOT NULL DEFAULT '', content_mark TEXT NOT NULL DEFAULT '', " +
            "source_msg_id TEXT NOT NULL DEFAULT '', text TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT '', " +
            "time TEXT NOT NULL DEFAULT '', date TEXT NOT NULL DEFAULT '', due_time TEXT NOT NULL DEFAULT '', " +
            "done INTEGER NOT NULL DEFAULT 0, deleted INTEGER NOT NULL DEFAULT 0, deleted_at TEXT NOT NULL DEFAULT '', " +
            "pre_delete_done INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL DEFAULT '', origin TEXT NOT NULL DEFAULT '')")
        db.execSQL("CREATE TABLE IF NOT EXISTS done_changes (mark TEXT NOT NULL, field TEXT NOT NULL, val TEXT NOT NULL, PRIMARY KEY(mark, field))")
        db.execSQL("CREATE TABLE IF NOT EXISTS notify_times (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
        db.execSQL("CREATE TABLE IF NOT EXISTS handled_marks (mark TEXT NOT NULL, field TEXT NOT NULL, val TEXT NOT NULL, PRIMARY KEY(mark, field))")
        db.execSQL("CREATE INDEX IF NOT EXISTS idx_handled_cm ON handled_marks(field, val)")
        db.execSQL("CREATE TABLE IF NOT EXISTS deepseek_sent (mark TEXT PRIMARY KEY, cm TEXT NOT NULL DEFAULT '', ts REAL NOT NULL DEFAULT 0)")
        db.execSQL("CREATE INDEX IF NOT EXISTS idx_sent_cm ON deepseek_sent(cm)")
        db.execSQL("CREATE TABLE IF NOT EXISTS triage_log (seq INTEGER PRIMARY KEY AUTOINCREMENT, line TEXT NOT NULL)")
        migrateLegacy(db)
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
        // v1 为 payload/kv 混合表；按关系化 schema 重建（已按用户要求清空本地旧数据）
        for (t in arrayOf("kv", "captured", "todos", "manual_pending", "done_changes",
            "notify_times", "handled_marks", "deepseek_sent", "triage_log")) {
            db.execSQL("DROP TABLE IF EXISTS $t")
        }
        onCreate(db)
    }

    override fun onOpen(db: SQLiteDatabase) {
        super.onOpen(db)
        try { db.enableWriteAheadLogging() } catch (_: Exception) { }
    }

    private fun cvOf(o: JSONObject, cols: Array<String>, bools: Set<String>): ContentValues {
        val cv = ContentValues()
        for (c in cols) {
            val v = o.opt(c)
            when {
                c in bools -> cv.put(c, if (o.optBoolean(c, false)) 1 else 0)
                v is Boolean -> cv.put(c, if (v) "1" else "0")
                v is Int -> cv.put(c, v)
                v is Long -> cv.put(c, v)
                v is Double -> cv.put(c, v)
                v != null && v != JSONObject.NULL -> cv.put(c, v.toString())
                else -> cv.put(c, "")
            }
        }
        return cv
    }

    private fun rowToJson(c: android.database.Cursor, cols: Array<String>, bools: Set<String>): JSONObject {
        val o = JSONObject()
        for (col in cols) {
            val idx = c.getColumnIndex(col)
            if (idx < 0) continue
            if (col in bools) o.put(col, c.getInt(idx) != 0)
            else o.put(col, c.getString(idx) ?: "")
        }
        return o
    }

    private fun writeRows(db: SQLiteDatabase, table: String, cols: Array<String>, bools: Set<String>, arr: JSONArray) {
        db.delete(table, null, null)
        for (i in 0 until arr.length()) {
            val o = arr.optJSONObject(i) ?: continue
            db.insertWithOnConflict(table, null, cvOf(o, cols, bools), SQLiteDatabase.CONFLICT_REPLACE)
        }
    }

    private fun readRows(db: SQLiteDatabase, table: String, cols: Array<String>, bools: Set<String>): JSONArray {
        val arr = JSONArray()
        val c = db.rawQuery("SELECT * FROM $table", null)
        try {
            while (c.moveToNext()) arr.put(rowToJson(c, cols, bools))
        } finally { c.close() }
        return arr
    }

    private fun writeEav(db: SQLiteDatabase, table: String, keyCol: String, o: JSONObject) {
        db.delete(table, null, null)
        val it = o.keys()
        while (it.hasNext()) {
            val k = it.next()
            val v = o.opt(k)
            if (v is JSONObject) {
                val fit = v.keys()
                while (fit.hasNext()) {
                    val f = fit.next()
                    val fv = v.opt(f)
                    if (fv == null || fv == JSONObject.NULL) continue
                    val cv = ContentValues().apply {
                        put(keyCol, k); put("field", f)
                        put("val", if (fv is Boolean) (if (fv) "1" else "0") else fv.toString())
                    }
                    db.insertWithOnConflict(table, null, cv, SQLiteDatabase.CONFLICT_REPLACE)
                }
            } else if (v is Boolean) {
                val cv = ContentValues().apply {
                    put(keyCol, k); put("field", "done"); put("val", if (v) "1" else "0")
                }
                db.insertWithOnConflict(table, null, cv, SQLiteDatabase.CONFLICT_REPLACE)
            }
        }
    }

    private fun readEav(db: SQLiteDatabase, table: String, keyCol: String): JSONObject {
        val out = JSONObject()
        val c = db.rawQuery("SELECT * FROM $table", null)
        try {
            while (c.moveToNext()) {
                val k = c.getString(c.getColumnIndex(keyCol))
                val f = c.getString(c.getColumnIndex("field"))
                val raw = c.getString(c.getColumnIndex("val"))
                val entry = out.optJSONObject(k) ?: JSONObject().also { out.put(k, it) }
                entry.put(f, when (f) {
                    "ts" -> raw.toDoubleOrNull() ?: 0.0
                    "done", "deleted" -> raw == "1"
                    else -> raw
                })
            }
        } finally { c.close() }
        return out
    }

    private fun writeKv(db: SQLiteDatabase, table: String, keyCol: String, valCol: String, o: JSONObject) {
        db.delete(table, null, null)
        val it = o.keys()
        while (it.hasNext()) {
            val k = it.next()
            val v = o.optString(k, "")
            val cv = ContentValues().apply { put(keyCol, k); put(valCol, v) }
            db.insertWithOnConflict(table, null, cv, SQLiteDatabase.CONFLICT_REPLACE)
        }
    }

    private fun readKv(db: SQLiteDatabase, table: String, keyCol: String, valCol: String): JSONObject {
        val out = JSONObject()
        val c = db.rawQuery("SELECT * FROM $table", null)
        try {
            while (c.moveToNext()) {
                out.put(c.getString(c.getColumnIndex(keyCol)), c.getString(c.getColumnIndex(valCol)) ?: "")
            }
        } finally { c.close() }
        return out
    }

    private fun writeEntry(db: SQLiteDatabase, name: String, data: JSONObject) {
        when (name) {
            "captured.json" -> writeRows(db, "captured", CAPTURED_COLS, CAP_BOOL, data.optJSONArray("items") ?: JSONArray())
            "todos.json" -> writeRows(db, "todos", TODO_COLS, TODO_BOOL, data.optJSONArray("items") ?: JSONArray())
            "manual_pending.json" -> writeRows(db, "manual_pending", TODO_COLS, TODO_BOOL, data.optJSONArray("items") ?: JSONArray())
            "done_changes.json" -> writeEav(db, "done_changes", "mark", data)
            "handled_marks.json" -> writeEav(db, "handled_marks", "mark", data)
            "notify_times.json" -> writeKv(db, "notify_times", "k", "v", data)
            "deepseek_sent.json" -> {
                db.delete("deepseek_sent", null, null)
                val it = data.keys()
                while (it.hasNext()) {
                    val k = it.next()
                    val v = data.optJSONObject(k) ?: continue
                    db.insertWithOnConflict("deepseek_sent", null, ContentValues().apply {
                        put("mark", k)
                        put("cm", v.optString("cm", ""))
                        put("ts", v.optDouble("ts", 0.0))
                    }, SQLiteDatabase.CONFLICT_REPLACE)
                }
            }
        }
    }

    private fun readEntry(db: SQLiteDatabase, name: String): JSONObject? = when (name) {
        "captured.json" -> JSONObject().put("items", readRows(db, "captured", CAPTURED_COLS, CAP_BOOL))
        "todos.json" -> JSONObject().put("items", readRows(db, "todos", TODO_COLS, TODO_BOOL))
        "manual_pending.json" -> JSONObject().put("items", readRows(db, "manual_pending", TODO_COLS, TODO_BOOL))
        "done_changes.json" -> readEav(db, "done_changes", "mark")
        "handled_marks.json" -> readEav(db, "handled_marks", "mark")
        "notify_times.json" -> readKv(db, "notify_times", "k", "v")
        "deepseek_sent.json" -> {
            val out = JSONObject()
            val c = db.rawQuery("SELECT * FROM deepseek_sent", null)
            try {
                while (c.moveToNext()) {
                    out.put(c.getString(c.getColumnIndex("mark")), JSONObject()
                        .put("ts", c.getDouble(c.getColumnIndex("ts")))
                        .put("cm", c.getString(c.getColumnIndex("cm")) ?: ""))
                }
            } finally { c.close() }
            out
        }
        else -> null
    }

    fun readArray(name: String): JSONArray {
        val db = readableDatabase
        val o = readEntry(db, name) ?: return JSONArray()
        val arr = o.optJSONArray("items") ?: return JSONArray()
        // 兼容旧版按数组直接存储的 JSON 文件
        return arr
    }

    fun writeArray(name: String, arr: JSONArray) {
        val db = writableDatabase
        db.beginTransaction()
        try {
            writeEntry(db, name, JSONObject().put("items", arr))
            db.setTransactionSuccessful()
        } finally { db.endTransaction() }
    }

    fun readObject(name: String): JSONObject {
        val db = readableDatabase
        return readEntry(db, name) ?: JSONObject()
    }

    fun writeObject(name: String, o: JSONObject) {
        val db = writableDatabase
        db.beginTransaction()
        try {
            writeEntry(db, name, o)
            db.setTransactionSuccessful()
        } finally { db.endTransaction() }
    }

    /** 每 50 次插入才做一次 1500 行上限清理，避免主线程每次写日志都触发全表排序删除。 */
    private var insertsSinceTrim = 50

    fun appendLogLine(line: String) {
        val db = writableDatabase
        db.beginTransaction()
        try {
            db.insert("triage_log", null, ContentValues().apply { put("line", line) })
            insertsSinceTrim++
            if (insertsSinceTrim >= 50) {
                insertsSinceTrim = 0
                db.execSQL("DELETE FROM triage_log WHERE seq NOT IN (SELECT seq FROM triage_log ORDER BY seq DESC LIMIT 1500)")
            }
            db.setTransactionSuccessful()
        } finally { db.endTransaction() }
    }

    fun readLogText(): String {
        val sb = StringBuilder()
        val c = readableDatabase.rawQuery("SELECT line FROM triage_log ORDER BY seq", null)
        try {
            while (c.moveToNext()) sb.append(c.getString(0) ?: "")
        } finally { c.close() }
        return sb.toString().takeLast(64 * 1024)
    }

    fun clearAll() {
        val db = writableDatabase
        db.beginTransaction()
        try {
            for (t in arrayOf("captured", "todos", "manual_pending", "done_changes",
                "notify_times", "handled_marks", "deepseek_sent", "triage_log")) {
                db.delete(t, null, null)
            }
            db.setTransactionSuccessful()
        } finally { db.endTransaction() }
    }

    private fun migrateLegacy(db: SQLiteDatabase) {
        db.beginTransaction()
        try {
            for (name in LEGACY_FILES) {
                val f = File(filesDir, name)
                if (!f.exists()) continue
                try {
                    val s = f.readText(Charsets.UTF_8).trim()
                    if (s.isEmpty()) continue
                    if (s.startsWith("[")) {
                        writeEntry(db, name, JSONObject().put("items", JSONArray(s)))
                    } else {
                        writeEntry(db, name, JSONObject(s))
                    }
                } catch (_: Exception) { }
            }
            db.setTransactionSuccessful()
        } finally { db.endTransaction() }
        for (name in LEGACY_FILES) {
            val f = File(filesDir, name)
            if (f.exists()) {
                try { f.renameTo(File(filesDir, name + ".bak")) } catch (_: Exception) { }
            }
        }
    }
}
