package com.example.wecomcapture

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.concurrent.locks.ReentrantLock
import kotlin.concurrent.withLock

/**
 * 手机本地持久化：采集流水、待办清单、勾选变更、运行日志全部在 App 私有 filesDir。
 * 合并待办按本地标记检测：相同标记不合并；本地整理的待办标记必须匹配本地原始采集记录。
 */
class LocalStore(ctx: Context) {
    private val appCtx = ctx.applicationContext
    private val db = LocalDb(ctx)
    private val capturedFile = File(ctx.filesDir, "captured.json")
    private val todosFile = File(ctx.filesDir, "todos.json")
    private val doneChangesFile = File(ctx.filesDir, "done_changes.json")
    private val manualPendingFile = File(ctx.filesDir, "manual_pending.json")
    private val notifyTimesFile = File(ctx.filesDir, "notify_times.json")
    private val handledMarksFile = File(ctx.filesDir, "handled_marks.json")
    private val deepseekSentFile = File(ctx.filesDir, "deepseek_sent.json")

    fun loadCaptured(): List<CaptureItem> = GLOBAL_LOCK.withLock {
        val arr = readArray(capturedFile)
        val out = ArrayList<CaptureItem>(arr.length())
        for (i in 0 until arr.length()) out.add(CaptureItem.fromJson(arr.getJSONObject(i)))
        out
    }

    fun loadTodos(): List<TodoItem> = GLOBAL_LOCK.withLock {
        val arr = readArray(todosFile)
        val out = ArrayList<TodoItem>(arr.length())
        for (i in 0 until arr.length()) {
            val t = TodoItem.fromJson(arr.getJSONObject(i))
            if (t.text.isNotBlank()) out.add(t)
        }
        out
    }

    /** 追加采集记录：时间按「采集时间 + 通知时间对比」，本地计算 mk1 与 mc1 并按三者去重。 */
    fun addCaptured(items: List<CaptureItem>): Int = GLOBAL_LOCK.withLock {
        val current = readArray(capturedFile)
        val known = HashSet<String>()
        val knownMarks = HashSet<String>()
        val knownContent = HashSet<String>()
        for (i in 0 until current.length()) {
            val o = current.getJSONObject(i)
            known.add(o.optString("id", ""))
            knownMarks.add(o.optString("mark", ""))
            val cm = o.optString("content_mark", "")
            if (cm.isNotBlank()) knownContent.add(cm)
        }
        val notifyTimes = readObject(notifyTimesFile)
        val handled = readObject(handledMarksFile)
        val sent = readObject(deepseekSentFile)
        var added = 0
        for (raw in items) {
            val text = MarkUtil.cleanContent(raw.text)
            if (text.isBlank()) continue
            val notifyTime = raw.notifyTime.ifBlank { notifyTimes.optString(contentKey(text), "") }
            val captureTime = raw.captureTime.ifBlank { raw.time }
            val time = CaptureItem.resolveTime(captureTime, notifyTime)
            val mark = MarkUtil.computeMark(raw.sourceHint, raw.senderHint, text, time)
            val cm = MarkUtil.computeContentMark(text)
            if (!known.add(raw.id) || !knownMarks.add(mark) || !knownContent.add(cm)) continue
            // 已编辑/删除或已发给 DeepSeek 的聊天记录，重新采集时不会再生成待办或重复发送
            if (isHandled(mark, cm, handled) || isSent(mark, cm, sent)) continue
            val it = raw.copy(
                text = text, time = time, captureTime = captureTime,
                notifyTime = notifyTime, mark = mark, contentMark = cm
            )
            current.put(it.toJson())
            added++
        }
        if (added > 0) {
            trimToLast(current, MAX_CAPTURED)
            writeArray(capturedFile, current)
        }
        added
    }

    /** 去掉群通知常见的「发送人：」前缀，供通知与屏幕文字互相匹配时间。 */
    fun contentKey(text: String): String {
        val s = MarkUtil.norm(text)
        val m = Regex("^[^：:]{1,20}[：:]\\s*(.+)$").find(s) ?: return s
        val prefix = m.groupValues[1].trim()
        if (prefix.matches(Regex(".*[。？！?!，,；;].*"))) return s
        return m.groupValues[2].trim()
    }

    fun notifyTimeMap(): Map<String, String> = GLOBAL_LOCK.withLock {
        val o = readObject(notifyTimesFile)
        val out = HashMap<String, String>()
        val it = o.keys()
        while (it.hasNext()) {
            val k = it.next()
            out[k] = o.optString(k, "")
        }
        out
    }

    /** 记住通知真实时间，供同内容的屏幕文字采集回退/对比使用。 */
    fun rememberNotifyTime(text: String, notifyTime: String) = GLOBAL_LOCK.withLock {
        if (text.isBlank() || notifyTime.isBlank()) return@withLock
        val o = readObject(notifyTimesFile)
        o.put(contentKey(text), notifyTime)
        while (o.length() > 600) o.remove(o.keys().next())
        writeObject(notifyTimesFile, o)
    }

    /** 通知拆出的发送人存同一张 notify_times 表，键加 sender: 前缀，不升级数据库、不清空本地数据。 */
    private val SENDER_KEY_PREFIX = "sender:"

    fun rememberNotifySender(text: String, sender: String) = GLOBAL_LOCK.withLock {
        if (text.isBlank() || sender.isBlank()) return@withLock
        val o = readObject(notifyTimesFile)
        o.put(SENDER_KEY_PREFIX + contentKey(text), sender)
        while (o.length() > 600) o.remove(o.keys().next())
        writeObject(notifyTimesFile, o)
    }

    fun notifySenderMap(): Map<String, String> = GLOBAL_LOCK.withLock {
        val o = readObject(notifyTimesFile)
        val out = HashMap<String, String>()
        val it = o.keys()
        while (it.hasNext()) {
            val k = it.next()
            if (k.startsWith(SENDER_KEY_PREFIX)) out[k.removePrefix(SENDER_KEY_PREFIX)] = o.optString(k, "")
        }
        out
    }

    /** 若此前已按空发送人存下同内容记录，现在拿到了发送人则回填并重算标记。 */
    fun applyNotifySender(text: String, sender: String): Boolean = GLOBAL_LOCK.withLock {
        if (text.isBlank() || sender.isBlank()) return@withLock false
        val key = contentKey(text)
        val arr = readArray(capturedFile)
        var changed = false
        for (i in 0 until arr.length()) {
            val o = arr.getJSONObject(i)
            val t = o.optString("text", "")
            if (t.isBlank() || contentKey(t) != key) continue
            if (o.optString("sender_hint", "").isNotBlank()) continue
            o.put("sender_hint", sender)
            o.put("mark", MarkUtil.computeMark(
                o.optString("source_hint", ""), sender, t, o.optString("time", "")
            ))
            changed = true
        }
        if (changed) writeArray(capturedFile, arr)
        changed
    }

    /** 若此前已按采集时间存下同内容记录，现在拿到了通知时间则回填并重算标记。 */
    fun applyNotifyTime(text: String, notifyTime: String): Boolean = GLOBAL_LOCK.withLock {
        if (text.isBlank() || notifyTime.isBlank()) return@withLock false
        val key = contentKey(text)
        val arr = readArray(capturedFile)
        var changed = false
        for (i in 0 until arr.length()) {
            val o = arr.getJSONObject(i)
            val t = o.optString("text", "")
            if (t.isBlank() || contentKey(t) != key) continue
            if (o.optString("notify_time", "").isNotBlank()) continue
            val captureTime = o.optString("capture_time", o.optString("time", ""))
            val newTime = CaptureItem.resolveTime(captureTime, notifyTime)
            val newMark = MarkUtil.computeMark(
                o.optString("source_hint", ""), o.optString("sender_hint", ""), t, newTime
            )
            o.put("notify_time", notifyTime)
            o.put("capture_time", captureTime)
            o.put("time", newTime)
            o.put("mark", newMark)
            o.put("content_mark", MarkUtil.computeContentMark(t))
            changed = true
        }
        if (changed) writeArray(capturedFile, arr)
        changed
    }

    /** 取尚未整理的最新 max 条采集记录（离线方案 b，与服务端/原项目「最新消息优先」一致）。 */
    fun pendingItems(max: Int): List<CaptureItem> = GLOBAL_LOCK.withLock {
        val arr = readArray(capturedFile)
        val handled = readObject(handledMarksFile)
        val sent = readObject(deepseekSentFile)
        val out = ArrayList<CaptureItem>()
        for (i in 0 until arr.length()) {
            val o = arr.getJSONObject(i)
            if (o.optBoolean("triaged", false) || o.optBoolean("sent_to_deepseek", false)) continue
            val mark = o.optString("mark", "")
            val cm = o.optString("content_mark", "")
            if (isHandled(mark, cm, handled) || isSent(mark, cm, sent)) continue
            out.add(CaptureItem.fromJson(o))
        }
        return@withLock if (max > 0 && out.size > max) out.takeLast(max) else out
    }

    /** 取尚未上传群晖的最早 max 条原始采集记录（在线方案 a 用）。 */
    fun pendingUploadItems(max: Int): List<CaptureItem> = GLOBAL_LOCK.withLock {
        val arr = readArray(capturedFile)
        val out = ArrayList<CaptureItem>()
        for (i in 0 until arr.length()) {
            val o = arr.getJSONObject(i)
            if (o.optBoolean("uploaded", false)) continue
            out.add(CaptureItem.fromJson(o))
            if (out.size >= max) break
        }
        out
    }

    fun pendingCount(): Int = GLOBAL_LOCK.withLock {
        val arr = readArray(capturedFile)
        var n = 0
        for (i in 0 until arr.length()) if (!arr.getJSONObject(i).optBoolean("triaged", false)) n++
        n
    }

    fun pendingUploadCount(): Int = GLOBAL_LOCK.withLock {
        val arr = readArray(capturedFile)
        var n = 0
        for (i in 0 until arr.length()) if (!arr.getJSONObject(i).optBoolean("uploaded", false)) n++
        n
    }

    fun markTriaged(ids: Set<String>) = GLOBAL_LOCK.withLock {
        if (ids.isEmpty()) return@withLock
        val arr = readArray(capturedFile)
        for (i in 0 until arr.length()) {
            val o = arr.getJSONObject(i)
            if (ids.contains(o.optString("id", ""))) o.put("triaged", true)
        }
        writeArray(capturedFile, arr)
    }

    fun markUploaded(ids: Set<String>) = GLOBAL_LOCK.withLock {
        if (ids.isEmpty()) return@withLock
        val arr = readArray(capturedFile)
        for (i in 0 until arr.length()) {
            val o = arr.getJSONObject(i)
            if (ids.contains(o.optString("id", ""))) o.put("uploaded", true)
        }
        writeArray(capturedFile, arr)
    }

    /** 本地采集标记表，用于校验本地生成待办的标记匹配。 */
    fun capturedMarks(): Set<String> = GLOBAL_LOCK.withLock {
        val arr = readArray(capturedFile)
        val out = HashSet<String>()
        for (i in 0 until arr.length()) {
            val m = arr.getJSONObject(i).optString("mark", "")
            if (m.isNotBlank()) out.add(m)
        }
        out
    }

    /** DeepSeek 已发送账本：请求前落盘，重连/重启后绝不重复发送。 */
    fun markSentToDeepseek(keys: Collection<String>, cmByKey: Map<String, String> = emptyMap()) =
        GLOBAL_LOCK.withLock {
            if (keys.isEmpty()) return@withLock
            val o = readObject(deepseekSentFile)
            val ts = System.currentTimeMillis()
            for (k in keys) {
                if (k.isBlank()) continue
                o.put(k, JSONObject().put("ts", ts).put("cm", cmByKey[k] ?: ""))
            }
            while (o.length() > 50000) o.remove(o.keys().next())
            writeObject(deepseekSentFile, o)
            // 同时标记本地采集流水，避免客户端重启后重复本机整理
            val arr = readArray(capturedFile)
            var changed = false
            for (i in 0 until arr.length()) {
                val row = arr.getJSONObject(i)
                val mark = row.optString("mark", "")
                val id = row.optString("id", "")
                if (keys.contains(mark) || keys.contains(id)) {
                    row.put("sent_to_deepseek", true)
                    changed = true
                }
            }
            if (changed) writeArray(capturedFile, arr)
        }

    fun sentToDeepseek(): JSONObject = GLOBAL_LOCK.withLock { readObject(deepseekSentFile) }

    fun isSent(mark: String, cm: String, sent: JSONObject): Boolean {
        if (mark.isNotBlank() && sent.has(mark)) return true
        if (cm.isBlank()) return false
        val it = sent.keys()
        while (it.hasNext()) {
            val o = sent.optJSONObject(it.next()) ?: continue
            if (o.optString("cm", "") == cm) return true
        }
        return false
    }

    /** 用户编辑/删除过的标记账本，供重新采集与整理时抑制。 */
    fun handledMarks(): JSONObject = GLOBAL_LOCK.withLock { readObject(handledMarksFile) }

    fun applyHandledMarks(marks: JSONObject) = GLOBAL_LOCK.withLock {
        if (marks.length() == 0) return@withLock
        val o = readObject(handledMarksFile)
        val it = marks.keys()
        while (it.hasNext()) {
            val k = it.next()
            val v = marks.opt(k) ?: continue
            val entry = if (v is JSONObject) v else JSONObject().put("deleted", false)
            val old = o.optJSONObject(k)
            if (old != null && (old.optLong("ts", 0L) > entry.optLong("ts", 0L))) continue
            o.put(k, entry)
        }
        while (o.length() > 50000) o.remove(o.keys().next())
        writeObject(handledMarksFile, o)
    }

    private fun recordHandled(mark: String, contentMark: String, fields: JSONObject) {
        if (mark.isBlank()) return
        val o = readObject(handledMarksFile)
        val entry = o.optJSONObject(mark) ?: JSONObject()
        val it = fields.keys()
        while (it.hasNext()) {
            val k = it.next()
            entry.put(k, fields.opt(k))
        }
        if (contentMark.isNotBlank()) entry.put("content_mark", contentMark)
        entry.put("ts", System.currentTimeMillis())
        o.put(mark, entry)
        while (o.length() > 50000) o.remove(o.keys().next())
        writeObject(handledMarksFile, o)
    }

    private fun isHandled(mark: String, cm: String, handled: JSONObject): Boolean {
        if (mark.isNotBlank() && handled.has(mark)) return true
        if (cm.isBlank()) return false
        val it = handled.keys()
        while (it.hasNext()) {
            val o = handled.optJSONObject(it.next()) ?: continue
            if (o.optString("content_mark", "") == cm) return true
        }
        return false
    }

    /**
     * 按标记与消息内容特征值合并待办：相同 mk1 或相同 mc1 均视为同一待办，不重复合并。
     * 已编辑/删除的标记（handled_marks）不再重新生成；写回时按「待完成时间优先」降序。
     */
    fun mergeTodos(newItems: List<TodoItem>): Int = mergeTodosReturningNew(newItems).size

    /** 同 mergeTodos，同时返回本次真正新增的待办列表（供通知栏瞬时提示）。 */
    fun mergeTodosReturningNew(newItems: List<TodoItem>): List<TodoItem> = GLOBAL_LOCK.withLock {
        val arr = readArray(todosFile)
        val byMark = LinkedHashMap<String, JSONObject>()
        val byContent = HashMap<String, String>()
        fun similarToExisting(text: String, timeStr: String, m: String): Boolean {
            if (!m.startsWith("mk1:")) return false
            for ((oldM, old) in byMark) {
                if (oldM == m || !oldM.startsWith("mk1:")) continue
                if (MarkUtil.similarContent(text, old.optString("text", ""), timeStr, old.optString("time", "")))
                    return true
            }
            return false
        }
        for (i in 0 until arr.length()) {
            val o = arr.getJSONObject(i)
            val m = o.optString("mark", "").ifBlank { o.optString("id", "") }
            if (m.isNotBlank()) {
                val cm = o.optString("content_mark", "")
                if (cm.isNotBlank()) byContent[cm] = m
                if (similarToExisting(o.optString("text", ""), o.optString("time", ""), m)) continue
                byMark[m] = o
            }
        }
        val localMarks = capturedMarks()
        val handled = readObject(handledMarksFile)
        val changes = readObject(doneChangesFile)
        val addedMarks = HashSet<String>()
        for (it in newItems) {
            val m = it.localMark
            if (m.isBlank() || it.text.isBlank()) continue
            // 离线整理（mk1:）的标记必须匹配本地采集记录；手动待办（manual:）无原始记录，只做同标记去重
            if (it.origin == "local" && m.startsWith("mk1:") && !localMarks.contains(m)) continue
            val cm = it.contentMark
            // 服务端全量下发的是权威状态（含 done / deleted / text / due_time），
            // 不能被本机「已处理账本」拦截，否则已删除待办在全量同步时永远补不回「已删除」页；
            // 账本只用于拦截本机离线整理重新采集出的已删除记录
            val handledEntry = if (it.origin == "server") null else handledEntry(m, cm, handled)
            if (handledEntry != null && handledEntry.optBoolean("deleted", false)) continue
            if (byMark.containsKey(m)) {
                // 相同标记绝不重复合并；但本地若残留空正文/空完成时间，用服务端正文补齐
                val old = byMark[m] ?: continue
                if (old.optString("text", "").isBlank() && it.text.isNotBlank()) {
                    old.put("text", it.text)
                    if (old.optString("due_time", "").isBlank() && it.dueTime.isNotBlank()) {
                        old.put("due_time", it.dueTime)
                    }
                    if (old.optString("content_mark", "").isBlank() && cm.isNotBlank()) {
                        old.put("content_mark", cm)
                    }
                    byMark[m] = old
                }
                continue
            }
            if (cm.isNotBlank() && byContent.containsKey(cm)) continue      // 相同消息内容特征值，视为同一待办
            if (similarToExisting(it.text, it.time, m)) continue            // 同一通知在不同群转发，按一条消息算
            val row = it.copy(id = m, mark = m).toJson()
            if (it.stateChangedAt > 0.0) row.put("state_changed_at", it.stateChangedAt)
            else bumpStateChangedAt(row)
            val ch = changeFields(changes.opt(m))
            if (ch.has("done")) row.put("done", ch.optBoolean("done", false))
            if (ch.has("deleted")) row.put("deleted", ch.optBoolean("deleted", false))
            if (ch.has("text")) row.put("text", ch.optString("text", it.text))
            if (ch.has("due_time")) row.put("due_time", ch.optString("due_time", ""))
            if (handledEntry != null) {
                if (handledEntry.has("text")) row.put("text", handledEntry.optString("text", it.text))
                if (handledEntry.has("due_time")) row.put("due_time", handledEntry.optString("due_time", ""))
            }
            byMark[m] = row
            addedMarks.add(m)
            if (cm.isNotBlank()) byContent[cm] = m
        }
        val values = ArrayList(byMark.values.filter { it.optString("text", "").isNotBlank() })
        values.sortWith(compareByDescending<JSONObject> { if (it.optString("due_time", "").isNotBlank()) 1 else 0 }
            .thenByDescending { it.optString("due_time", "") }
            .thenByDescending { it.optString("time", "") }
            .thenByDescending { it.optString("date", "") })
        val merged = JSONArray()
        for (o in values) merged.put(o)
        trimToLast(merged, MAX_TODOS)
        writeArray(todosFile, merged)
        val added = ArrayList<TodoItem>()
        for (o in values) {
            val m = o.optString("mark", "").ifBlank { o.optString("id", "") }
            if (addedMarks.contains(m)) added.add(TodoItem.fromJson(o))
        }
        added
    }

    /** 兼容旧的布尔勾选值与新的对象变更值。 */
    private fun changeFields(v: Any?): JSONObject = when (v) {
        is JSONObject -> v
        is Boolean -> JSONObject().put("done", v)
        else -> JSONObject()
    }

    /** 把 epoch 秒/毫秒或 YYYY-MM-DD HH:MM:SS 转成 epoch 秒；失败返回 0。 */
    private fun epochOf(v: Any?): Double {
        if (v == null) return 0.0
        if (v is Number) {
            val d = v.toDouble()
            return if (d > 1e12) d / 1000.0 else d
        }
        val s = v.toString().trim()
        if (s.isEmpty()) return 0.0
        val num = s.toDoubleOrNull()
        if (num != null) return if (num > 1e12) num / 1000.0 else num
        return try {
            val fmt = java.text.SimpleDateFormat("yyyy-MM-dd HH:mm:ss", java.util.Locale.US)
            fmt.parse(s.take(19))?.time?.let { it / 1000.0 } ?: 0.0
        } catch (e: Exception) {
            0.0
        }
    }

    /** 本地状态变动时推进最后状态变动时间（严格递增，避免同秒仲裁失败）。 */
    private fun bumpStateChangedAt(o: JSONObject): Double {
        val old = epochOf(o.optDouble("state_changed_at", 0.0))
        val now = System.currentTimeMillis() / 1000.0
        val next = maxOf(now, old + 0.001)
        o.put("state_changed_at", next)
        o.put("updated_at", TimeUtil.now())
        return next
    }

    private fun handledEntry(mark: String, cm: String, handled: JSONObject): JSONObject? {
        if (mark.isNotBlank() && handled.has(mark)) return handled.optJSONObject(mark)
        if (cm.isBlank()) return null
        val it = handled.keys()
        while (it.hasNext()) {
            val o = handled.optJSONObject(it.next()) ?: continue
            if (o.optString("content_mark", "") == cm) return o
        }
        return null
    }

    /** 应用群晖下发的勾选、编辑、完成时间与软删除覆盖（不改变未下发的字段）。 */
    fun applyDoneOverrides(overrides: JSONObject) = GLOBAL_LOCK.withLock {
        if (overrides.length() == 0) return@withLock
        val arr = readArray(todosFile)
        val pending = readObject(doneChangesFile)
        var changed = false
        var pendingChanged = false
        for (i in 0 until arr.length()) {
            val o = arr.getJSONObject(i)
            val m = o.optString("mark", "")
            val ov = overrides.opt(m) ?: continue
            val fields = changeFields(ov)
            if (fields.length() == 0) continue
            // 按最后状态变动时间仲裁：服务端账本时间不晚于本地时保留本地状态
            val localAt = epochOf(o.optDouble("state_changed_at", 0.0))
            var ovAt = epochOf(fields.optDouble("state_changed_at", 0.0))
            if (ovAt <= 0.0) ovAt = epochOf(fields.optDouble("ts", 0.0)) // 兼容旧账本
            if (localAt > 0.0 && ovAt > 0.0 && ovAt <= localAt) continue
            // 本地未同步变更只有在比服务端更新时才优先；否则服务端新覆盖生效并清理本地残留
            if (pending.has(m)) {
                val localTs = changeFields(pending.opt(m)).optLong("ts", 0L)
                var srvTs = fields.optDouble("ts", 0.0).toLong()
                if (srvTs > 0L && srvTs < 1_000_000_000_000L) srvTs *= 1000L
                val localMs = if (localTs > 0L && localTs < 1_000_000_000_000L) localTs * 1000L else localTs
                if (localMs >= srvTs && localMs > 0L) continue
                pending.remove(m)
                pendingChanged = true
            }
            o.put("state_changed_at", ovAt)
            if (fields.has("done")) o.put("done", fields.optBoolean("done", false))
            appendLog("服务端覆盖 $m done=${o.optBoolean("done", false)} seq=${fields.optLong("seq", 0L)} ts=${fields.optDouble("ts", 0.0)}")
            if (fields.has("text") && fields.optString("text", "").isNotBlank()) {
                o.put("text", fields.optString("text", ""))
            }
            if (fields.has("due_time") && fields.optString("due_time", "").isNotBlank()) {
                o.put("due_time", fields.optString("due_time", ""))
            }
            if (fields.has("deleted")) {
                val del = fields.optBoolean("deleted", false)
                val wasDeleted = o.optBoolean("deleted", false)
                o.put("deleted", del)
                if (del) {
                    if (!o.has("pre_delete_done")) o.put("pre_delete_done", o.optBoolean("done", false))
                    o.put("deleted_at", fields.optString("deleted_at", TimeUtil.now()))
                } else {
                    o.put("deleted_at", "")
                    // 只有从「已删除」真正恢复、且本批未下发 done 时才还原删除前勾选；
                    // 否则会把同批下发的 done=true 错误覆盖回 pre_delete_done
                    if (wasDeleted && !fields.has("done") && o.has("pre_delete_done")) {
                        o.put("done", o.optBoolean("pre_delete_done", false))
                    }
                    o.remove("pre_delete_done")
                }
            }
            if (fields.has("text") || fields.has("due_time") || fields.has("deleted")) {
                recordHandled(m, o.optString("content_mark", ""), fields)
            }
            changed = true
        }
        if (changed) writeArray(todosFile, arr)
        if (pendingChanged) writeObject(doneChangesFile, pending)
    }

    private fun updateTodoFields(id: String, fields: JSONObject): String? = GLOBAL_LOCK.withLock {
        if (fields.has("text") && fields.optString("text", "").isBlank()) return@withLock null
        val arr = readArray(todosFile)
        var mark: String? = null
        val now = TimeUtil.now()
        for (i in 0 until arr.length()) {
            val o = arr.getJSONObject(i)
            val m = o.optString("mark", "").ifBlank { o.optString("id", "") }
            if (m != id) continue
            fields.put("ts", System.currentTimeMillis())
            val it = fields.keys()
            while (it.hasNext()) {
                val k = it.next()
                if (k != "ts") o.put(k, fields.opt(k))
            }
            fields.put("state_changed_at", bumpStateChangedAt(o))
            appendLog("本地变更 $m ${fields.toString().take(80)}")
            val ch = readObject(doneChangesFile)
            ch.put(m, fields)
            writeObject(doneChangesFile, ch)
            recordHandled(m, o.optString("content_mark", ""), fields)
            mark = m
            break
        }
        writeArray(todosFile, arr)
        mark
    }

    fun setTodoDone(id: String, done: Boolean): String? =
        updateTodoFields(id, JSONObject().put("done", done))

    /** 软删除/恢复：保留原位置所需字段，恢复时还原删除前的勾选状态。 */
    fun setTodoDeleted(id: String, deleted: Boolean): String? {
        val fields = JSONObject().put("deleted", deleted)
        return GLOBAL_LOCK.withLock {
            val arr = readArray(todosFile)
            var mark: String? = null
            var cm = ""
            val now = TimeUtil.now()
            for (i in 0 until arr.length()) {
                val o = arr.getJSONObject(i)
                val m = o.optString("mark", "").ifBlank { o.optString("id", "") }
                if (m != id) continue
                if (deleted) {
                    if (!o.has("pre_delete_done")) o.put("pre_delete_done", o.optBoolean("done", false))
                    o.put("deleted_at", now)
                } else {
                    o.put("deleted_at", "")
                    if (o.has("pre_delete_done")) {
                        val prev = o.optBoolean("pre_delete_done", false)
                        o.put("done", prev)
                        fields.put("done", prev)
                        o.remove("pre_delete_done")
                    }
                }
                o.put("deleted", deleted)
                fields.put("state_changed_at", bumpStateChangedAt(o))
                fields.put("ts", System.currentTimeMillis())
                cm = o.optString("content_mark", "")
                mark = m
                break
            }
            writeArray(todosFile, arr)
            val hit = mark
            if (hit != null) {
                val ch = readObject(doneChangesFile)
                ch.put(hit, fields)
                writeObject(doneChangesFile, ch)
                recordHandled(hit, cm, fields)
            }
            hit
        }
    }

    /** 编辑待办内容与完成时间。 */
    fun updateTodo(id: String, text: String, dueTime: String): String? =
        updateTodoFields(id, JSONObject().put("text", text).put("due_time", dueTime))

    fun pendingDoneChanges(): JSONObject = GLOBAL_LOCK.withLock { readObject(doneChangesFile) }
    fun clearDoneChanges() = GLOBAL_LOCK.withLock { writeObject(doneChangesFile, JSONObject()) }

    /** 仅当变更与当前记录一致时移除，避免清掉用户刚做的更新。 */
    fun removeDoneChange(mark: String, done: Boolean) = GLOBAL_LOCK.withLock {
        val o = readObject(doneChangesFile)
        if (o.has(mark) && changeFields(o.opt(mark)).optBoolean("done", false) == done) {
            o.remove(mark)
            writeObject(doneChangesFile, o)
        }
    }

    /** 群晖已确认的变更才从待同步队列移除。 */
    fun removeDoneChange(mark: String) = GLOBAL_LOCK.withLock {
        val o = readObject(doneChangesFile)
        if (o.has(mark)) {
            o.remove(mark)
            writeObject(doneChangesFile, o)
        }
    }

    /** 离线手动添加的待办排队，恢复在线后按原标记补传。 */
    fun addManualPending(todo: TodoItem) = GLOBAL_LOCK.withLock {
        val arr = readArray(manualPendingFile)
        val m = todo.localMark
        for (i in 0 until arr.length()) {
            if (arr.getJSONObject(i).optString("mark", "") == m) return@withLock
        }
        arr.put(todo.toJson())
        trimToLast(arr, MAX_TODOS)
        writeArray(manualPendingFile, arr)
    }

    fun pendingManualTodos(): List<TodoItem> = GLOBAL_LOCK.withLock {
        val arr = readArray(manualPendingFile)
        val out = ArrayList<TodoItem>(arr.length())
        for (i in 0 until arr.length()) out.add(TodoItem.fromJson(arr.getJSONObject(i)))
        out
    }

    fun markManualSynced(ids: Set<String>) = GLOBAL_LOCK.withLock {
        if (ids.isEmpty()) return@withLock
        val arr = readArray(manualPendingFile)
        val keep = JSONArray()
        for (i in 0 until arr.length()) {
            val o = arr.getJSONObject(i)
            if (!ids.contains(o.optString("mark", ""))) keep.put(o)
        }
        writeArray(manualPendingFile, keep)
    }

    /** 兼容旧调用：软删除待办并进入「已删除」页。 */
    fun deleteTodo(id: String): String? = setTodoDeleted(id, true)

    fun clearAll() = GLOBAL_LOCK.withLock { db.clearAll() }

    fun clearCaptured() = GLOBAL_LOCK.withLock { writeArray(capturedFile, JSONArray()) }
    fun clearTodos() = GLOBAL_LOCK.withLock { writeArray(todosFile, JSONArray()) }

    /** 修改基准日后清除本地早于基准日的待办（含已完成/已删除）及其待同步变更，避免旧记录残留。 */
    fun pruneTodosBefore(baseDate: String): Int = GLOBAL_LOCK.withLock {
        if (baseDate.isBlank()) return@withLock 0
        val arr = readArray(todosFile)
        val keep = JSONArray()
        val removed = HashSet<String>()
        for (i in 0 until arr.length()) {
            val o = arr.optJSONObject(i) ?: continue
            val d = o.optString("date", "")
            if (d.isNotBlank() && d < baseDate) {
                val m = o.optString("mark", "").ifBlank { o.optString("id", "") }
                if (m.isNotBlank()) removed.add(m)
            } else {
                keep.put(o)
            }
        }
        if (removed.isEmpty()) return@withLock 0
        writeArray(todosFile, keep)
        val ch = readObject(doneChangesFile)
        var changed = false
        for (m in removed) {
            if (ch.has(m)) { ch.remove(m); changed = true }
        }
        if (changed) writeObject(doneChangesFile, ch)
        removed.size
    }
    /** 清除已完成：改为移入「已删除」页，仍可恢复。 */
    fun clearDoneTodos() = GLOBAL_LOCK.withLock {
        val arr = readArray(todosFile)
        val ch = readObject(doneChangesFile)
        val now = TimeUtil.now()
        for (i in 0 until arr.length()) {
            val o = arr.getJSONObject(i)
            if (!o.optBoolean("done", false) || o.optBoolean("deleted", false)) continue
            val m = o.optString("mark", "").ifBlank { o.optString("id", "") }
            if (m.isBlank()) continue
            val fields = JSONObject().put("deleted", true)
                .put("pre_delete_done", true)
                .put("deleted_at", now)
                .put("ts", System.currentTimeMillis())
            o.put("deleted", true)
            o.put("pre_delete_done", true)
            o.put("deleted_at", now)
            o.put("updated_at", now)
            ch.put(m, fields)
            recordHandled(m, o.optString("content_mark", ""), fields)
        }
        writeArray(todosFile, arr)
        writeObject(doneChangesFile, ch)
    }

    fun appendLog(msg: String) = GLOBAL_LOCK.withLock {
        db.appendLogLine("[${TimeUtil.now()}] $msg\n")
    }

    /** 「查看日志」优先展示无障碍诊断行，避免被同步与界面读库日志挤出显示窗口。 */
    fun readLog(): String = GLOBAL_LOCK.withLock {
        val lines = db.readLogText().lineSequence().toList()
        if (lines.isEmpty()) return@withLock "（暂无整理日志）"
        val diag = lines.filter {
            it.contains("[a11y]") || it.contains("[alive]") || it.contains("无障碍服务") || it.contains("通知监听")
        }.takeLast(80)
        val head = if (diag.isEmpty()) "" else
            "【无障碍与保活诊断 ${diag.size} 条】\n" + diag.joinToString("\n") + "\n\n【最近日志】\n"
        head + lines.takeLast(16).joinToString("\n")
    }

    private fun readArray(f: File): JSONArray = db.readArray(f.name)

    private fun writeArray(f: File, arr: JSONArray) {
        db.writeArray(f.name, arr)
        if (f.name == "todos.json") {
            val items = ArrayList<TodoItem>(arr.length())
            for (i in 0 until arr.length()) items.add(TodoItem.fromJson(arr.getJSONObject(i)))
            TodoNotifier.refreshSummary(appCtx, items)
        }
    }

    private fun readObject(f: File): JSONObject = db.readObject(f.name)

    private fun writeObject(f: File, o: JSONObject) = db.writeObject(f.name, o)

    private fun trimToLast(arr: JSONArray, max: Int) {
        while (arr.length() > max) arr.remove(0)
    }

    companion object {
        /** 全局锁：MainActivity、Service、后台整理线程会各自创建 LocalStore 实例，必须共享同一把锁。 */
        private val GLOBAL_LOCK = ReentrantLock()
        const val MAX_CAPTURED = 500
        const val MAX_TODOS = 300
    }
}
