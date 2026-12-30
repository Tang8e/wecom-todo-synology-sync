package com.example.wecomcapture

import android.content.Context
import android.os.Handler
import android.os.Looper
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

/**
 * 手机端在线/离线双方案协调器：
 * - 能连上群晖（方案 a）：只把带本地标记的采集记录通过 mTLS 发给群晖，拉取服务端统一整理后的待办分发；
 * - 连不上群晖（方案 b）：本机调用 DeepSeek 整理，未上传记录留在本地待网络恢复后补传。
 * 合并时按本地标记检测，相同标记不合并。
 */
object SyncCoordinator {
    private val executor = Executors.newSingleThreadExecutor()
    private val running = AtomicBoolean(false)
    private val pendingSync = AtomicBoolean(false)
    private val pendingFull = AtomicBoolean(false)
    /** 任意同步完成后通知界面刷新（SSE 触发的同步没有 callback，必须靠它刷新 UI） */
    @Volatile
    var onSyncComplete: (() -> Unit)? = null

    fun syncAsync(ctx: Context, full: Boolean = false, callback: ((String) -> Unit)? = null) {
        if (!running.compareAndSet(false, true)) {
            // 正在同步时又收到 SSE 事件：标记补跑一次，避免丢掉最后一个事件
            if (full) pendingFull.set(true) else pendingSync.set(true)
            callback?.invoke("同步进行中，稍后补同步")
            return
        }
        val app = ctx.applicationContext
        executor.execute {
            val result = try {
                syncSync(app, forceLocal = false, full = full)
            } catch (e: Exception) {
                "同步失败：${e.javaClass.simpleName}: ${(e.message ?: "").take(80)}"
            } finally {
                running.set(false)
            }
            onSyncComplete?.let { cb -> Handler(Looper.getMainLooper()).post { cb() } }
            if (callback != null) {
                Handler(Looper.getMainLooper()).post { callback(result) }
            }
            if (pendingFull.compareAndSet(true, false)) syncAsync(app, full = true)
            else if (pendingSync.compareAndSet(true, false)) syncAsync(app)
        }
    }

    /** 勾选/编辑/删除/恢复后立即推送变更到群晖；离线时变更留在 done_changes.json 等待补传。 */
    fun pushDoneAsync(ctx: Context, mark: String, done: Boolean, callback: ((String) -> Unit)? = null) {
        pushTodoChangesAsync(ctx, callback)
    }

    fun pushTodoChangesAsync(ctx: Context, callback: ((String) -> Unit)? = null) {
        val app = ctx.applicationContext
        executor.execute {
            try {
                val store = LocalStore(app)
                val changes = store.pendingDoneChanges()
                var pushed = 0
                val it = changes.keys()
                while (it.hasNext()) {
                    val m = it.next()
                    val fields = fieldsOf(changes.opt(m))
                    if (fields.length() == 0) continue
                    val r = SyncClient.postTodoUpdate(app, m, fields)
                    store.appendLog("上报变更 $m ${fields.toString().take(80)} ok=${r.ok} ${r.message.take(40)}")
                    if (r.ok) {
                        store.removeDoneChange(m)
                        pushed++
                    } else {
                        AppPrefs.setLastServerStatus(app, "离线：${r.message}")
                        callback?.let { cb ->
                            Handler(Looper.getMainLooper()).post { cb("离线，待办变更已暂存待补传") }
                        }
                        return@execute
                    }
                }
                AppPrefs.setLastServerStatus(app, "在线（mTLS）· 待办变更已同步")
                if (callback != null) {
                    Handler(Looper.getMainLooper()).post { callback("待办变更已同步（$pushed 条）") }
                }
            } catch (e: Exception) {
                if (callback != null) {
                    Handler(Looper.getMainLooper()).post {
                        callback("离线，待办变更已暂存待补传：${e.javaClass.simpleName}")
                    }
                }
            }
        }
    }

    private fun fieldsOf(v: Any?): JSONObject = when (v) {
        is JSONObject -> v
        is Boolean -> JSONObject().put("done", v)
        else -> JSONObject()
    }

    /** 手动点「+」：在线走群晖同步，离线走本机 DeepSeek 整理。 */
    fun triageOrSyncAsync(ctx: Context, callback: ((String) -> Unit)? = null) {
        if (!running.compareAndSet(false, true)) {
            callback?.invoke("整理进行中，请稍候")
            return
        }
        val app = ctx.applicationContext
        executor.execute {
            val result = try {
                syncSync(app, forceLocal = true)
            } catch (e: Exception) {
                "整理失败：${e.javaClass.simpleName}: ${(e.message ?: "").take(80)}"
            } finally {
                running.set(false)
            }
            if (callback != null) {
                Handler(Looper.getMainLooper()).post { callback(result) }
            }
        }
    }

    private fun syncSync(ctx: Context, forceLocal: Boolean, full: Boolean = false): String {
        val store = LocalStore(ctx)
        val enabled = AppPrefs.serverEnabled(ctx)
        if (enabled) {
            val probe = SyncClient.probe(ctx)
            if (probe.ok) {
                return onlineSync(ctx, store, full = full)
            }
            val reason = probe.message
            AppPrefs.setLastServerStatus(ctx, "离线：$reason")
            store.appendLog("群晖不可达，切换方案 b：$reason")
            return if (forceLocal || shouldLocalTriage(ctx, store)) {
                val msg = DeepSeekClient.triageSync(ctx)
                "群晖离线（$reason）→ 本机整理：$msg"
            } else {
                "群晖离线（$reason），已采集 ${store.pendingUploadCount()} 条待补传"
            }
        }
        AppPrefs.setLastServerStatus(ctx, "未启用群晖")
        return if (forceLocal || shouldLocalTriage(ctx, store)) {
            DeepSeekClient.triageSync(ctx)
        } else {
            "群晖未启用，本地待整理 ${store.pendingCount()} 条"
        }
    }

    private fun onlineSync(ctx: Context, store: LocalStore, full: Boolean = false): String {
        // 待办上限 2000 条、全量仅几百 KB：始终按 since_seq=0 拉取，彻底消除游标追平后漏条目
        val seq = 0L
        val ts = 0.0
        var uploaded = 0
        var rejected = 0
        var newTodos = 0
        var doneSynced = 0
        val baseDate = AppPrefs.baseDate(ctx)

        // 0) 同步第一步：先上传本机全部待办内容与状态及最后状态变动时间，由服务端按时间合并账本
        val localTodos = store.loadTodos().filter { t ->
            t.text.isNotBlank() && (baseDate.isBlank() || t.date.isBlank() || t.date >= baseDate)
        }
        if (localTodos.isNotEmpty()) {
            val r = SyncClient.pushTodosSync(ctx, localTodos)
            if (r.ok) {
                store.appendLog("待办状态上传 ${localTodos.size} 条 -> 服务端合并新增 " +
                    "${r.data?.optInt("restored", 0) ?: 0}, 更新 ${r.data?.optInt("updated", 0) ?: 0}")
            } else {
                store.appendLog("待办状态上传失败：${r.message}")
            }
        }

        // 1) 先同步本机勾选/编辑/删除/恢复变更
        val doneChanges = store.pendingDoneChanges()
        val todoDates = HashMap<String, String>()
        if (baseDate.isNotBlank()) {
            for (t in store.loadTodos()) todoDates[t.localMark] = t.date
        }
        val doneIter = doneChanges.keys()
        while (doneIter.hasNext()) {
            val m = doneIter.next()
            if (baseDate.isNotBlank()) {
                val d = todoDates[m] ?: ""
                if (d.isNotBlank() && d < baseDate) {
                    store.removeDoneChange(m)
                    continue
                }
            }
            val fields = fieldsOf(doneChanges.opt(m))
            if (fields.length() == 0) continue
            val r = SyncClient.postTodoUpdate(ctx, m, fields)
            if (r.ok) {
                doneSynced++
                store.removeDoneChange(m)
            } else break
        }

        // 2) 上传本地未上传的原始采集记录（含本地标记）
        val pending = store.pendingUploadItems(100)
        if (pending.isNotEmpty()) {
            val r = SyncClient.push(ctx, pending)
            if (r.ok) {
                val data = r.data
                if (data != null) {
                    uploaded = data.optInt("accepted", 0)
                    rejected = data.optInt("rejected", 0)
                    val triage = data.optJSONObject("triage")
                    val triageInfo = if (triage != null) {
                        "，服务端整理候选 ${triage.optInt("candidates", 0)} 条"
                    } else ""
                    store.appendLog("方案 a 上传 ${pending.size} 条 -> 接收 $uploaded, 重复 ${data.optInt("duplicates", 0)}, 拒绝 $rejected$triageInfo")
                }
                store.markUploaded(pending.map { it.id }.toSet())
            } else {
                AppPrefs.setLastServerStatus(ctx, "上传失败：${r.message}")
                store.appendLog("方案 a 上传失败：${r.message}")
                return "群晖连接异常：${r.message}（未上传记录已保留）"
            }
        }

        // 2.5) 补传离线期间手动添加的待办（按原标记去重）
        val manualPending = store.pendingManualTodos()
        val manualSynced = HashSet<String>()
        for (todo in manualPending) {
            val r = SyncClient.postManualTodo(ctx, todo)
            if (r.ok) manualSynced.add(todo.localMark) else break
        }
        if (manualSynced.isNotEmpty()) store.markManualSynced(manualSynced)

        // 3) 拉取群晖统一整理后分发的待办（按标记合并，相同标记不合并）
        val s = SyncClient.sync(ctx, seq, ts)
        if (!s.ok) {
            AppPrefs.setLastServerStatus(ctx, "拉取失败：${s.message}")
            return "群晖同步失败：${s.message}"
        }
        var data = s.data
        if (data != null) {
            // 服务端重建为空库（stats.todos_total=0）才回推；增量拉取为空不代表空库
            if (data.optJSONObject("stats")?.optInt("todos_total", -1) == 0) {
                val local = store.loadTodos().filter { t ->
                    (t.text.isNotBlank() || t.done || t.deleted) &&
                        (baseDate.isBlank() || t.date.isBlank() || t.date >= baseDate)
                }
                if (local.isNotEmpty()) {
                    val r = SyncClient.restoreTodos(ctx, local)
                    if (r.ok) {
                        val again = SyncClient.sync(ctx, 0, 0.0)
                        if (again.ok && again.data != null) data = again.data
                    }
                }
            }
            val arr: JSONArray = data.optJSONArray("todos") ?: JSONArray()
            store.appendLog("同步拉取 seq=${data.optLong("seq", seq)} todos=${arr.length()} overrides=${data.optJSONObject("done_overrides")?.length() ?: 0}")
            val incoming = ArrayList<TodoItem>()
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                if (baseDate.isNotBlank()) {
                    val d = o.optString("date", "")
                    if (d.isNotBlank() && d < baseDate) continue
                }
                incoming.add(TodoItem(
                    id = o.optString("mark", ""),
                    text = o.optString("text", ""),
                    source = o.optString("source", ""),
                    time = o.optString("time", ""),
                    date = o.optString("date", ""),
                    done = o.optBoolean("done", false),
                    mark = o.optString("mark", ""),
                    sourceMsgId = o.optString("source_msg_id", ""),
                    origin = "server",
                    contentMark = o.optString("content_mark", ""),
                    dueTime = o.optString("due_time", ""),
                    deleted = o.optBoolean("deleted", false),
                    deletedAt = o.optString("deleted_at", ""),
                    preDeleteDone = o.optBoolean("pre_delete_done", false),
                    updatedAt = o.optString("updated_at", "")
                ))
            }
            val added = store.mergeTodosReturningNew(incoming)
            newTodos = added.size
            val ov = data.optJSONObject("done_overrides")
            if (ov != null) store.applyDoneOverrides(ov)
            val sup = data.optJSONObject("suppressed_marks")
            if (sup != null) store.applyHandledMarks(sup)
            val seenSeq = data.optLong("seen_seq", 0L)
            val serverSeq = data.optLong("seq", seq)
            if (seenSeq > 0L && seenSeq >= serverSeq) {
                // 另一端已查看最新待办，本端也清除提示
                TodoNotifier.clearNewAlert(ctx)
            } else if (added.isNotEmpty()) {
                val fresh = added.filter { !it.done && !it.deleted }
                if (fresh.isNotEmpty()) TodoNotifier.notifyNew(ctx, fresh)
            }
            AppPrefs.setSyncCursor(ctx, serverSeq)
            AppPrefs.setSyncTs(ctx, System.currentTimeMillis().toDouble() / 1000.0)
        }
        AppPrefs.setLastServerStatus(ctx, "在线（mTLS）· 服务端统一整理")
        val total = store.loadTodos().size
        val msg = "群晖在线：上传 $uploaded 条，分发新增 $newTodos 条，勾选同步 $doneSynced 条，本地共 $total 条待办"
        store.appendLog(msg)
        return msg
    }

    private fun shouldLocalTriage(ctx: Context, store: LocalStore): Boolean {
        if (!AppPrefs.autoTriage(ctx)) return false
        val pending = store.pendingCount()
        val sinceLast = System.currentTimeMillis() - AppPrefs.lastTriageMs(ctx)
        return pending >= AppPrefs.minPending(ctx) &&
            sinceLast >= AppPrefs.minIntervalMin(ctx) * 60_000L
    }
}
