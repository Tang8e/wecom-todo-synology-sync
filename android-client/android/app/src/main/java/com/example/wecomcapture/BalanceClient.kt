package com.example.wecomcapture

import android.content.Context
import org.json.JSONObject
import java.net.URL
import javax.net.ssl.HttpsURLConnection

/**
 * 用本地 Key 直连 DeepSeek /user/balance 查询余额（只读、不计费）。
 * Key 来自 AppPrefs.apiKey(ctx)：设置页覆盖值 > assets/config.json 内置值。
 */
object BalanceClient {
    private const val LOW_THRESHOLD = 0.1

    /** 返回 (ok, 余额文案, low)。 */
    fun query(ctx: Context): Triple<Boolean, String, Boolean> {
        val key = AppPrefs.apiKey(ctx).trim()
        val base = AppPrefs.baseUrl(ctx).trim().trimEnd('/')
        if (key.isEmpty()) return Triple(false, "未设置 API Key", false)
        if (!base.startsWith("https://")) return Triple(false, "API 地址无效", false)
        val conn = try {
            URL(base + "/user/balance").openConnection() as HttpsURLConnection
        } catch (_: Exception) {
            return Triple(false, "余额查询失败", false)
        }
        return try {
            conn.requestMethod = "GET"
            conn.connectTimeout = AppPrefs.connectTimeoutMs(ctx)
            conn.readTimeout = 12000
            conn.setRequestProperty("Authorization", "Bearer $key")
            conn.setRequestProperty("Accept", "application/json")
            val code = conn.responseCode
            val body = (if (code >= 400) conn.errorStream else conn.inputStream)
                ?.bufferedReader(Charsets.UTF_8)?.use { it.readText() } ?: ""
            if (code == 402) return Triple(false, "余额不足（HTTP 402）", true)
            if (code != 200) return Triple(false, "HTTP $code", false)
            val data = try { JSONObject(body) } catch (_: Exception) { return Triple(false, "余额返回格式错误", false) }
            val infos = data.optJSONArray("balance_infos")
                ?: return Triple(false, "未返回余额信息", false)
            val parts = mutableListOf<String>()
            var total: Double? = null
            var banned = false
            for (i in 0 until infos.length()) {
                val info = infos.optJSONObject(i) ?: continue
                val cur = info.optString("currency", "")
                val raw = info.optString("total_balance", "?")
                val symbol = if (cur.equals("CNY", ignoreCase = true)) "¥" else "$cur "
                parts.add("$symbol$raw")
                if (cur.equals("CNY", ignoreCase = true) || total == null) {
                    total = raw.toDoubleOrNull()
                }
                if (info.optBoolean("is_banned", false)) banned = true
            }
            if (parts.isEmpty()) return Triple(false, "未返回余额信息", false)
            val low = banned || (total != null && total <= LOW_THRESHOLD)
            Triple(true, parts.joinToString(" / "), low)
        } catch (_: Exception) {
            Triple(false, "余额查询失败", false)
        } finally {
            try { conn.disconnect() } catch (_: Exception) { }
        }
    }
}
