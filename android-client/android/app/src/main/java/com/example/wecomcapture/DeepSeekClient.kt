package com.example.wecomcapture

import android.content.Context
import android.os.Handler
import android.os.Looper
import org.json.JSONArray
import org.json.JSONObject
import java.io.OutputStream
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

/**
 * 手机端直连 DeepSeek /chat/completions 整理待办。
 * 沿用原电脑端规则：固定 system prompt 前缀 + 当前时间后置；模型只输出 id+text，
 * source / time / date 由本地按 id 回填；日志与异常信息不写消息正文、不写密钥。
 */
object DeepSeekClient {
    private val executor = Executors.newSingleThreadExecutor()
    private val running = AtomicBoolean(false)

    private fun systemPrompt(identity: String, extraRules: String): String {
        val roleLine = if (identity.isBlank()) "" else "你服务于：$identity。\n"
        val extraLine = if (extraRules.isBlank()) "" else "\n补充要求：$extraRules\n"
        return """你是企业微信待办整理器。把输入的新消息语义提炼成简洁待办，禁止原样搬运正文。
$roleLine
背景：消息多来自语音转写，开头常混入拼音首字母、数字或乱码（如「f b `老师」「r n l今下午」「Z V T3.8孩子」），请忽略这些前缀按正文理解，不要因错字误判；语义完全无法辨认的跳过。$extraLine
规则：
1. 过滤寒暄、确认（收到/好的/谢谢）、表情、纯图片/文件/链接、系统通知、表扬、寻物启事、纯闲聊，以及对话已以「好的/谢谢」等确认收尾的已办结事项。
2. 以输入中的「当前时间」为基准，过滤截止时间已过的事项，不要把已办完的事留在待办里。
3. 把通知、讨论、提问归纳成明确的动作：保留动作、对象、截止时间、地点、责任人，去掉口语和重复。
4. 每条输入消息对应输出至多一条待办；**不要把不同 id 或不同 mark 的消息合并成一条**，也不要把同一通知在不同群/不同客户端的重复消息合并（系统已按本地标记自动去重）。同一条消息含多个事项时写进同一条 text。每条 text 不超过 60 字，用简洁中文表达；若整批无需要用户处理的事项，输出空数组 []。
5. 每条结果只保留输入消息的原 id 和提炼后的 text；不要编造 id，不要输出 mark、source、time、date、done 字段（由程序按 id 与本地标记绑定回填）。
6. 若消息含明确的完成或截止时间（如「周一上午9点前」「明天放学前」「12月28日前」），以输入末尾的「当前时间」为基准换算成 `YYYY-MM-DD HH:MM`，在对应结果对象里输出 `"due_time": "YYYY-MM-DD HH:MM"`；若消息没有明确完成时间，不要输出 due_time 字段。
7. 只输出 JSON 数组，元素形如 {"id": "...", "text": "..."} 或 {"id": "...", "text": "...", "due_time": "YYYY-MM-DD HH:MM"}，不要任何解释文字或代码块标记。"""
    }

    fun triageAsync(ctx: Context, callback: ((String) -> Unit)? = null) {
        if (!running.compareAndSet(false, true)) {
            callback?.invoke("整理进行中，请稍候")
            return
        }
        val app = ctx.applicationContext
        executor.execute {
            val result = try {
                triageSync(app)
            } catch (e: Exception) {
                "整理失败：${describe(e)}"
            } finally {
                running.set(false)
            }
            if (callback != null) {
                Handler(Looper.getMainLooper()).post { callback(result) }
            }
        }
    }

    fun triageSync(ctx: Context): String {
        val key = AppPrefs.apiKey(ctx)
        if (key.isBlank()) return "assets/config.json 未读到 API Key，请检查配置或重新编译"

        val store = LocalStore(ctx)
        val items = store.pendingItems(AppPrefs.maxMessages(ctx))
        if (items.isEmpty()) return "暂无待整理的新采集"

        val rawUrl = AppPrefs.baseUrl(ctx).trim()
        val url = if (rawUrl.endsWith("/chat/completions")) rawUrl else rawUrl.trimEnd('/') + "/chat/completions"
        if (!url.startsWith("https://")) return "API 地址必须以 https:// 开头"

        val lines = ArrayList<String>()
        for (m in items) {
            val content = m.text.replace("\n", " ").replace("\r", " ")
            lines.add("- id=${m.id} | mark=${m.localMark} | 时间=${m.time} | 来源=${m.source()} | 内容=$content")
        }
        // 固定提示语在前、每次变化的「当前时间」在末尾，与电脑端一致，利于前缀缓存命中
        val userContent = "以下是新消息，请按规则整理为待办 JSON：\n" +
            lines.joinToString("\n") + "\n当前时间：" + TimeUtil.now()

        val req = JSONObject()
            .put("model", AppPrefs.model(ctx))
            .put("temperature", AppPrefs.temperature(ctx))
            .put("max_tokens", AppPrefs.maxTokens(ctx))
            .put("messages", JSONArray()
                .put(JSONObject().put("role", "system").put(
                    "content", systemPrompt(AppPrefs.identity(ctx), AppPrefs.extraRules(ctx))))
                .put(JSONObject().put("role", "user").put("content", userContent)))

        // 写前账本：请求 DeepSeek 前先落盘已发送标记，重启/重连后绝不重复发送
        val cmByKey = HashMap<String, String>()
        for (m in items) {
            cmByKey[m.localMark] = m.localContentMark
            cmByKey[m.id] = m.localContentMark
        }
        store.markSentToDeepseek(cmByKey.keys, cmByKey)

        val conn = URL(url).openConnection() as HttpURLConnection
        conn.requestMethod = "POST"
        conn.connectTimeout = 10_000
        conn.readTimeout = 45_000
        conn.setRequestProperty("Content-Type", "application/json; charset=utf-8")
        conn.setRequestProperty("Authorization", "Bearer $key")
        conn.doOutput = true
        try {
            conn.outputStream.use { os: OutputStream ->
                os.write(req.toString().toByteArray(Charsets.UTF_8))
                os.flush()
            }
            val code = conn.responseCode
            val resp = (if (code >= 400) conn.errorStream else conn.inputStream)
                ?.bufferedReader(Charsets.UTF_8)?.use { it.readText() } ?: ""
            if (code != 200) {
                val detail = try {
                    JSONObject(resp).optJSONObject("error")?.optString("message", "") ?: ""
                } catch (_: Exception) {
                    ""
                }
                store.appendLog("请求失败 HTTP $code")
                return when (code) {
                    401 -> "API Key 无效（401），请检查设置"
                    402 -> "DeepSeek 余额不足（402）"
                    429 -> "请求过于频繁（429），请稍后再试"
                    else -> "接口返回 HTTP $code ${detail.take(80)}"
                }
            }

            val root = JSONObject(resp)
            val reply = root.optJSONArray("choices")
                ?.optJSONObject(0)?.optJSONObject("message")?.optString("content", "") ?: ""
            val usage = root.optJSONObject("usage")
            val validById = HashMap<String, CaptureItem>()
            for (it in items) validById[it.id] = it

            val todos = ArrayList<TodoItem>()
            val arr = extractJsonArray(reply)
            for (i in 0 until arr.length()) {
                val row = arr.optJSONObject(i) ?: continue
                val mid = row.optString("id", "").trim()
                val text = MarkUtil.cleanContent(row.optString("text", "")).take(60)
                val meta = validById[mid] ?: continue // 只接受本次输入中的真实 id
                if (text.isEmpty()) continue
                todos.add(TodoItem(
                    id = meta.localMark,
                    mark = meta.localMark,
                    sourceMsgId = mid,
                    text = text,
                    source = meta.source(),
                    time = meta.time,
                    date = meta.date,
                    done = false,
                    origin = "local",
                    contentMark = meta.localContentMark,
                    dueTime = TimeUtil.normalizeDueTime(row.optString("due_time", ""))
                        .ifBlank { meta.time.take(16) }
                ))
            }

            val merged = store.mergeTodos(todos)
            store.markTriaged(validById.keys)
            AppPrefs.setLastTriageMs(ctx, System.currentTimeMillis())
            val tokenInfo = if (usage != null) {
                " 输入=${usage.optInt("prompt_tokens", 0)} 输出=${usage.optInt("completion_tokens", 0)}"
            } else ""
            store.appendLog("整理完成 输入=${items.size} 条 待办=${merged} 条$tokenInfo")
            return "整理完成：${items.size} 条采集 → ${merged} 条待办$tokenInfo"
        } finally {
            conn.disconnect()
        }
    }

    private fun extractJsonArray(raw: String): JSONArray {
        val start = raw.indexOf('[')
        val end = raw.lastIndexOf(']')
        if (start < 0 || end <= start) return JSONArray()
        return try {
            JSONArray(raw.substring(start, end + 1))
        } catch (_: Exception) {
            JSONArray()
        }
    }

    private fun describe(e: Exception): String = when (e) {
        is java.net.SocketTimeoutException -> "网络超时，检查手机联网"
        is javax.net.ssl.SSLException -> "HTTPS 证书异常，检查系统时间或网络"
        is java.net.UnknownHostException -> "无法解析域名，检查手机联网"
        else -> "${e.javaClass.simpleName}: ${(e.message ?: "").take(80)}"
    }
}
