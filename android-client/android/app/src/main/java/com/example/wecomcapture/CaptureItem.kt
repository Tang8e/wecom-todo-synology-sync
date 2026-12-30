package com.example.wecomcapture

import java.security.MessageDigest
import java.text.ParseException
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

data class CaptureItem(
    val channel: String,
    val text: String,
    val sourceHint: String = "",
    val senderHint: String = "",
    val time: String = TimeUtil.now(),
    val triaged: Boolean = false,
    val mark: String = "",
    val uploaded: Boolean = false,
    /** 采集时刻（收到通知或屏幕文字的时刻） */
    val captureTime: String = "",
    /** 通知真实时间 sbn.postTime；无障碍采集无通知时间时为空 */
    val notifyTime: String = "",
    /** 按消息正文本地计算的特征值 mc1:，用于跨端按内容合并 */
    val contentMark: String = ""
) {
    val date: String
        get() = if (time.length >= 10 && time[4] == '-') time.substring(0, 10) else TimeUtil.today()

    val id: String
        get() = makeId(channel, sourceHint, senderHint, text)

    /** 本地对原始聊天记录计算的标记；缺省时即时计算。 */
    val localMark: String
        get() = if (mark.isNotBlank()) mark else MarkUtil.markOf(this)

    val localContentMark: String
        get() = if (contentMark.isNotBlank()) contentMark else MarkUtil.contentMarkOf(this)

    fun source(): String =
        listOf(sourceHint.trim(), senderHint.trim()).filter { it.isNotEmpty() }.joinToString("·")

    fun toJson(): org.json.JSONObject = org.json.JSONObject()
        .put("id", id)
        .put("channel", channel)
        .put("channel_class", "wecom")
        .put("text", text)
        .put("source_hint", sourceHint)
        .put("sender_hint", senderHint)
        .put("time", time)
        .put("date", date)
        .put("triaged", triaged)
        .put("mark", localMark)
        .put("content_mark", localContentMark)
        .put("uploaded", uploaded)
        .put("capture_time", captureTime)
        .put("notify_time", notifyTime)

    /** 上报群晖服务端的标准记录（字段与电脑端一致）。 */
    fun toServerJson(clientId: String): org.json.JSONObject = org.json.JSONObject()
        .put("id", id)
        .put("client_id", clientId)
        .put("channel", channel)
        .put("channel_class", "wecom")
        .put("session", sourceHint)
        .put("sender", senderHint)
        .put("content", text)
        .put("time", time)
        .put("date", date)
        .put("mark", localMark)
        .put("content_mark", localContentMark)

    companion object {
        /** 采集时间与通知时间对比：两者都有时取更早者（通知时间通常更早、是真实消息时间），
         * 只有采集时间时按采集时间，都没有时取当前时间。 */
        fun resolveTime(captureTime: String, notifyTime: String): String {
            val cap = TimeUtil.parse(captureTime)
            val not = TimeUtil.parse(notifyTime)
            val ms = when {
                cap != null && not != null -> minOf(cap, not)
                cap != null -> cap
                not != null -> not
                else -> System.currentTimeMillis()
            }
            return TimeUtil.format(ms)
        }

        fun fromJson(o: org.json.JSONObject): CaptureItem = CaptureItem(
            channel = o.optString("channel", "capture"),
            text = o.optString("text", ""),
            sourceHint = o.optString("source_hint", ""),
            senderHint = o.optString("sender_hint", ""),
            time = o.optString("time", TimeUtil.now()),
            triaged = o.optBoolean("triaged", false),
            mark = o.optString("mark", ""),
            uploaded = o.optBoolean("uploaded", false),
            captureTime = o.optString("capture_time", ""),
            notifyTime = o.optString("notify_time", ""),
            contentMark = o.optString("content_mark", "")
        )
    }
}

data class TodoItem(
    val id: String,
    val text: String,
    val source: String,
    val time: String,
    val date: String,
    val done: Boolean = false,
    val mark: String = "",
    val sourceMsgId: String = "",
    val origin: String = "",
    val contentMark: String = "",
    /** 完成时间/待完成时间：YYYY-MM-DD HH:MM，显示格式为「完成时间 事项」 */
    val dueTime: String = "",
    /** 软删除：true 时进入「已删除」页，可恢复回之前的位置 */
    val deleted: Boolean = false,
    val deletedAt: String = "",
    val preDeleteDone: Boolean = false,
    val updatedAt: String = "",
    /** 最后状态变动时间（epoch 秒）；客户端同步前上传，服务端据此按时间合并账本 */
    val stateChangedAt: Double = 0.0
) {
    val localMark: String get() = if (mark.isNotBlank()) mark else id

    /** 显示格式：完成时间 事项（未设置完成时间时只显示事项） */
    val displayText: String
        get() = if (dueTime.isBlank()) text else "$dueTime $text".trim()

    fun toJson(): org.json.JSONObject = org.json.JSONObject()
        .put("id", localMark)
        .put("mark", localMark)
        .put("content_mark", contentMark)
        .put("source_msg_id", sourceMsgId)
        .put("text", text)
        .put("source", source)
        .put("time", time)
        .put("date", date)
        .put("due_time", dueTime)
        .put("done", done)
        .put("deleted", deleted)
        .put("deleted_at", deletedAt)
        .put("pre_delete_done", preDeleteDone)
        .put("updated_at", updatedAt)
        .put("state_changed_at", stateChangedAt)
        .put("origin", origin)

    companion object {
        fun fromJson(o: org.json.JSONObject): TodoItem = TodoItem(
            id = o.optString("id", ""),
            text = o.optString("text", ""),
            source = o.optString("source", ""),
            time = o.optString("time", ""),
            date = o.optString("date", ""),
            done = o.optBoolean("done", false),
            mark = o.optString("mark", ""),
            sourceMsgId = o.optString("source_msg_id", ""),
            origin = o.optString("origin", ""),
            contentMark = o.optString("content_mark", ""),
            dueTime = o.optString("due_time", ""),
            deleted = o.optBoolean("deleted", false),
            deletedAt = o.optString("deleted_at", ""),
            preDeleteDone = o.optBoolean("pre_delete_done", false),
            updatedAt = o.optString("updated_at", ""),
            stateChangedAt = o.optDouble("state_changed_at", 0.0)
        )

        /** 三端一致排序：先按待完成时间降序，没有待完成时间的按采集时间降序。 */
        fun sort(items: List<TodoItem>): List<TodoItem> =
            items.sortedWith(compareByDescending<TodoItem> { if (it.dueTime.isNotBlank()) 1 else 0 }
                .thenByDescending { it.dueTime }
                .thenByDescending { it.time }
                .thenByDescending { it.date })

        fun split(items: List<TodoItem>): Triple<List<TodoItem>, List<TodoItem>, List<TodoItem>> {
            val pending = sort(items.filter { !it.deleted && !it.done })
            val done = sort(items.filter { !it.deleted && it.done })
            val deleted = sort(items.filter { it.deleted })
            return Triple(pending, done, deleted)
        }
    }
}

object TimeUtil {
    private val FMT = SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.CHINA)

    @Synchronized
    fun format(ms: Long): String = FMT.format(Date(ms))

    @Synchronized
    fun parse(s: String): Long? {
        if (s.isBlank()) return null
        return try {
            FMT.parse(s)?.time
        } catch (_: ParseException) {
            null
        }
    }

    /** 把用户填写的完成时间规范成 YYYY-MM-DD HH:MM；留空返回空串。 */
    @Synchronized
    fun normalizeDueTime(raw: String): String {
        val s = raw.trim()
        if (s.isEmpty()) return ""
        val fmts = arrayOf(
            "yyyy-MM-dd HH:mm:ss", "yyyy-MM-dd HH:mm",
            "yyyy/MM/dd HH:mm:ss", "yyyy/MM/dd HH:mm",
            "yyyy-MM-dd", "yyyy/MM/dd", "HH:mm:ss", "HH:mm"
        )
        for (f in fmts) {
            try {
                val d = SimpleDateFormat(f, Locale.CHINA).parse(s) ?: continue
                val out = if (s.length <= 5) {
                    today() + " " + SimpleDateFormat("HH:mm", Locale.CHINA).format(d)
                } else {
                    SimpleDateFormat("yyyy-MM-dd HH:mm", Locale.CHINA).format(d)
                }
                return out
            } catch (_: ParseException) {
                continue
            }
        }
        return ""
    }

    /** 把用户选择的完成时间解析成时间戳，供日期/时间选择器回显。 */
    @Synchronized
    fun parseDue(s: String): Long? {
        val norm = normalizeDueTime(s)
        if (norm.isBlank()) return null
        return try {
            SimpleDateFormat("yyyy-MM-dd HH:mm", Locale.CHINA).parse(norm)?.time
        } catch (_: ParseException) {
            null
        }
    }

    fun now(): String = format(System.currentTimeMillis())
    fun today(): String = now().substring(0, 10)
}

fun makeId(channel: String, sourceHint: String, senderHint: String, text: String): String {
    val seed = "$channel|$sourceHint|$senderHint|$text"
    val digest = MessageDigest.getInstance("MD5").digest(seed.toByteArray(Charsets.UTF_8))
    val hex = digest.joinToString("") { "%02x".format(Locale.ROOT, it) }
    return "mobile-" + hex.take(16)
}
