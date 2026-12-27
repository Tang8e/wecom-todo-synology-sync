package com.example.wecomcapture

import java.security.MessageDigest
import java.text.SimpleDateFormat
import java.util.Locale

/**
 * 原始聊天记录本地标记（mk1）与正文特征值（mc1），必须与
 * server/core/marker.py、pc-client/marker.py 完全一致。
 *
 * mk1（整条记录特征值）：
 *   seed = "mk1" + "\u001f" + "wecom" + "\u001f" + norm(session) + "\u001f" + norm(sender) +
 *          "\u001f" + norm(content) + "\u001f" + norm(time).take(16)
 *   mark = "mk1:" + sha256(seed).hex.take(24)
 *
 * mc1（消息内容特征值，用于跨端按内容合并）：
 *   seed = "mc1" + "\u001f" + "wecom" + "\u001f" + norm(content)
 *   content_mark = "mc1:" + sha256(seed).hex.take(24)
 *
 * 标记完全由客户端本地对原始聊天记录计算，不依赖网络和大模型。
 */
object MarkUtil {
    private const val ALGO = "mk1"
    private const val CONTENT_ALGO = "mc1"
    private const val SEP = "\u001f"
    private val AT_ALL = Regex("[＠@]\\s*所有人\\s*[：:，,、\\s]*")
    private val EMPTY_BRACKETS = Regex("[【\\[（(]\\s*[】\\]）)]")

    /** 聊天正文清洗：去掉任意位置（开头/中间/末尾、可出现多次）的「@所有人」及残留标点，三端一致。 */
    fun cleanContent(v: String?): String =
        EMPTY_BRACKETS.replace(AT_ALL.replace(v ?: "", ""), "")
            .trim(' ', '\t', '\r', '\n', '，', ',', '、', '：', ':')

    fun norm(v: String?): String = cleanContent(v).replace(Regex("\\s+"), " ")

    fun computeMark(
        session: String?,
        sender: String?,
        content: String?,
        timeStr: String?,
        channelClass: String = "wecom"
    ): String {
        val t = norm(timeStr)
        val seed = listOf(
            ALGO,
            channelClass.ifBlank { "wecom" },
            norm(session),
            norm(sender),
            norm(content),
            if (t.length >= 16) t.substring(0, 16) else t
        ).joinToString(SEP)
        return "$ALGO:${sha256Hex(seed).take(24)}"
    }

    /** 仅按消息正文计算特征值：手机与电脑采到同一条消息时得到相同 mc1。 */
    fun computeContentMark(content: String?, channelClass: String = "wecom"): String {
        val seed = listOf(CONTENT_ALGO, channelClass.ifBlank { "wecom" }, norm(content)).joinToString(SEP)
        return "$CONTENT_ALGO:${sha256Hex(seed).take(24)}"
    }

    fun markOf(item: CaptureItem): String = computeMark(
        item.sourceHint, item.senderHint, item.text, item.time
    )

    fun contentMarkOf(item: CaptureItem): String = computeContentMark(item.text)

    /** 手动添加待办的标记，与聊天记录标记 mk1: 分属不同命名空间。 */
    fun makeManualMark(clientId: String, text: String, timeStr: String): String {
        val seed = listOf("manual-todo-v1", norm(clientId), norm(text), norm(timeStr).take(19))
            .joinToString(SEP)
        return "manual:${sha256Hex(seed).take(24)}"
    }

    fun isManualMark(mark: String): Boolean = mark.startsWith("manual:")

    // ===== 近似正文去重（同一通知在不同群/不同秒数转发时按一条消息算）=====
    // 与 server/core/marker.py、pc-client/marker.py 的 similar_content 算法逐项一致。
    private val SIM_PUNCT = Regex("[\\s，。、；：！？,\\.\\;:!?()（）\\[\\]【】\"'“”‘’/|·\\-_]")
    private val SIM_CLASS = Regex("(?:[一二三四五六七八九十\\d]年级[一二三四五六七八九十\\d]班|1[.．]\\d+班)")
    private const val SIM_THRESHOLD = 0.88
    private const val SIM_TIME_WINDOW_SEC = 600L

    fun normText(v: String?): String = (v ?: "").trim().replace(SIM_PUNCT, "")

    private fun simTime(v: String?): Long? {
        val s = (v ?: "").trim()
        if (s.length < 19) return null
        return try {
            SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.CHINA).parse(s.substring(0, 19))?.time
        } catch (_: Exception) {
            null
        }
    }

    fun similarContent(a: String?, b: String?, timeA: String? = "", timeB: String? = ""): Boolean {
        val x = normText(a)
        val y = normText(b)
        if (x.isEmpty() || y.isEmpty()) return false
        if (x == y) return true
        if (minOf(x.length, y.length) < 8) return false
        val ta = simTime(timeA)
        val tb = simTime(timeB)
        if (ta != null && tb != null && kotlin.math.abs(ta - tb) > SIM_TIME_WINDOW_SEC * 1000L) return false
        val ca = SIM_CLASS.findAll(x).map { it.value }.toSet()
        val cb = SIM_CLASS.findAll(y).map { it.value }.toSet()
        if (ca.isNotEmpty() && cb.isNotEmpty() && ca != cb) return false
        val m = x.length
        val n = y.length
        if (kotlin.math.abs(m - n) > maxOf(4, (0.25 * maxOf(m, n)).toInt())) return false
        var prev = IntArray(n + 1) { it }
        for (i in 1..m) {
            val cur = IntArray(n + 1) { it }
            val xi = x[i - 1]
            for (j in 1..n) {
                val cost = if (xi == y[j - 1]) 0 else 1
                cur[j] = minOf(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            }
            prev = cur
        }
        return 1.0 - prev[n].toDouble() / maxOf(m, n) >= SIM_THRESHOLD
    }

    private fun sha256Hex(seed: String): String {
        val digest = MessageDigest.getInstance("SHA-256").digest(seed.toByteArray(Charsets.UTF_8))
        return digest.joinToString("") { "%02x".format(Locale.ROOT, it) }
    }
}
