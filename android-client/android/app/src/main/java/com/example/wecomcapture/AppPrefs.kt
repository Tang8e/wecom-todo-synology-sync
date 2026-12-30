package com.example.wecomcapture

import android.content.Context
import org.json.JSONObject

/**
 * 配置优先级：App 内设置页保存的值 > assets/config.json 内置配置 > 代码默认值。
 * assets/config.json 随 APK 打包，含 DeepSeek API Key 与身份/补充规则，编译即生效。
 */
object AppPrefs {
    private const val NAME = "wecom_todo_phone_prefs"
    private const val ASSET_CONFIG = "config.json"

    private const val KEY_API_KEY = "api_key"
    private const val KEY_BASE_URL = "base_url"
    private const val KEY_MODEL = "model"
    private const val KEY_IDENTITY = "identity"
    private const val KEY_AUTO_TRIAGE = "auto_triage"
    private const val KEY_MIN_PENDING = "min_pending"
    private const val KEY_MIN_INTERVAL = "min_interval_min"
    private const val KEY_LAST_TRIAGE_MS = "last_triage_ms"
    private const val KEY_SERVER_URL = "server_url"
    private const val KEY_SERVER_CLIENT_ID = "server_client_id"
    private const val KEY_P12_PASSWORD = "p12_password"
    private const val KEY_SERVER_ENABLED = "server_enabled"
    private const val KEY_PER_TODO_NOTIFY = "per_todo_notify"
    private const val KEY_TRIPLE_TAP_CHECK = "triple_tap_check"
    private const val KEY_BASE_DATE = "base_date"

    const val DEFAULT_BASE_URL = "https://api.deepseek.com/v1"
    const val DEFAULT_MODEL = "deepseek-chat"
    const val DEFAULT_IDENTITY = "Your School、Your Name、Class Teacher"
    const val DEFAULT_SERVER_URL = "https://your-nas.example.com:60443"
    const val DEFAULT_CLIENT_ID = "phone-client"
    const val DEFAULT_P12_PASSWORD = ""

    @Volatile
    private var cachedBuiltIn: JSONObject? = null

    @Synchronized
    fun builtIn(ctx: Context): JSONObject {
        cachedBuiltIn?.let { return it }
        val obj = try {
            val text = ctx.assets.open(ASSET_CONFIG).bufferedReader(Charsets.UTF_8).use { it.readText() }
            JSONObject(text)
        } catch (_: Exception) {
            JSONObject()
        }
        cachedBuiltIn = obj
        return obj
    }

    private fun sp(ctx: Context) = ctx.getSharedPreferences(NAME, Context.MODE_PRIVATE)
    private fun deepseek(ctx: Context) = builtIn(ctx).optJSONObject("deepseek") ?: JSONObject()
    private fun identityBlock(ctx: Context) = builtIn(ctx).optJSONObject("identity") ?: JSONObject()
    private fun batch(ctx: Context) = builtIn(ctx).optJSONObject("batch") ?: JSONObject()
    private fun server(ctx: Context) = builtIn(ctx).optJSONObject("server") ?: JSONObject()

    private fun str(ctx: Context, key: String, fallback: String): String {
        val s = sp(ctx)
        return if (s.contains(key)) s.getString(key, "") ?: "" else fallback
    }

    private fun bool(ctx: Context, key: String, fallback: Boolean): Boolean =
        sp(ctx).getBoolean(key, fallback)

    private fun integer(ctx: Context, key: String, fallback: Int): Int =
        sp(ctx).getInt(key, fallback)

    fun apiKey(ctx: Context): String = str(ctx, KEY_API_KEY, deepseek(ctx).optString("api_key", ""))
    fun baseUrl(ctx: Context): String = str(ctx, KEY_BASE_URL, deepseek(ctx).optString("base_url", DEFAULT_BASE_URL))
    fun model(ctx: Context): String = str(ctx, KEY_MODEL, deepseek(ctx).optString("model", DEFAULT_MODEL))
    fun identity(ctx: Context): String = str(ctx, KEY_IDENTITY, identityBlock(ctx).optString("role_line", DEFAULT_IDENTITY))
    fun extraRules(ctx: Context): String = identityBlock(ctx).optString("extra_rules", "")

    /** 本人姓名集合：优先 identity.self_names，否则从身份描述中按顿号提取 2~4 字纯中文姓名。 */
    fun selfNames(ctx: Context): Set<String> {
        val out = LinkedHashSet<String>()
        val arr = identityBlock(ctx).optJSONArray("self_names")
        if (arr != null) {
            for (i in 0 until arr.length()) {
                val s = arr.optString(i).trim()
                if (s.length in 2..20) out.add(s)
            }
        }
        val roles = setOf("老师", "班主任", "学校", "小学", "中学", "实验", "年级", "班级", "校长", "主任")
        for (part in identity(ctx).split(Regex("[、,，;；/|]"))) {
            val s = part.trim()
            if (s.length in 2..4 && s.all { it in '\u4e00'..'\u9fff' } && roles.none { s.contains(it) }) {
                out.add(s)
            }
        }
        return out
    }
    fun temperature(ctx: Context): Double = deepseek(ctx).optDouble("temperature", 0.2)
    fun maxTokens(ctx: Context): Int = deepseek(ctx).optInt("max_tokens", 600)
    fun autoTriage(ctx: Context): Boolean = bool(ctx, KEY_AUTO_TRIAGE, batch(ctx).optBoolean("auto_triage", true))
    fun minPending(ctx: Context): Int = integer(ctx, KEY_MIN_PENDING, batch(ctx).optInt("min_pending", 3))
    fun minIntervalMin(ctx: Context): Int = integer(ctx, KEY_MIN_INTERVAL, batch(ctx).optInt("min_interval_min", 5))
    fun maxMessages(ctx: Context): Int = batch(ctx).optInt("max_messages", 40)
    fun lastTriageMs(ctx: Context): Long = sp(ctx).getLong(KEY_LAST_TRIAGE_MS, 0L)
    fun hasKey(ctx: Context): Boolean = apiKey(ctx).isNotBlank()

    /** API Key 留空表示沿用 config.json 内置值；只有填写新值才写入覆盖。 */
    fun saveApiKeyOverride(ctx: Context, apiKey: String) {
        val v = apiKey.trim()
        if (v.isEmpty()) return
        sp(ctx).edit().putString(KEY_API_KEY, v).apply()
    }

    /** 清除设置页覆盖，恢复使用 assets/config.json 内置 Key。 */
    fun clearApiKeyOverride(ctx: Context) {
        sp(ctx).edit().remove(KEY_API_KEY).apply()
    }

    fun save(
        ctx: Context,
        baseUrl: String,
        model: String,
        identity: String,
        autoTriage: Boolean,
        minPending: Int,
        minIntervalMin: Int
    ) {
        sp(ctx).edit()
            .putString(KEY_BASE_URL, baseUrl.trim().ifEmpty { DEFAULT_BASE_URL })
            .putString(KEY_MODEL, model.trim().ifEmpty { DEFAULT_MODEL })
            .putString(KEY_IDENTITY, identity.trim())
            .putBoolean(KEY_AUTO_TRIAGE, autoTriage)
            .putInt(KEY_MIN_PENDING, minPending.coerceIn(1, 50))
            .putInt(KEY_MIN_INTERVAL, minIntervalMin.coerceIn(0, 120))
            .apply()
    }

    fun setLastTriageMs(ctx: Context, ms: Long) {
        sp(ctx).edit().putLong(KEY_LAST_TRIAGE_MS, ms).apply()
    }

    // ===== 群晖服务端（mTLS 双向证书）配置 =====
    fun serverEnabled(ctx: Context): Boolean =
        sp(ctx).getBoolean(KEY_SERVER_ENABLED, server(ctx).optBoolean("enabled", true))

    fun serverBaseUrl(ctx: Context): String =
        str(ctx, KEY_SERVER_URL, server(ctx).optString("base_url", DEFAULT_SERVER_URL))

    fun clientId(ctx: Context): String =
        str(ctx, KEY_SERVER_CLIENT_ID, server(ctx).optString("client_id", DEFAULT_CLIENT_ID))

    /** 客户端 P12 证书口令：只取本机设置页填写的值，程序与配置不内置口令。 */
    fun p12Password(ctx: Context): String = sp(ctx).getString(KEY_P12_PASSWORD, "") ?: ""
    fun hasP12Password(ctx: Context): Boolean = p12Password(ctx).isNotBlank()

    /** 通知展示方式：true=每个待办单独一条常驻通知，false=汇总为一条。 */
    fun perTodoNotify(ctx: Context): Boolean = sp(ctx).getBoolean(KEY_PER_TODO_NOTIFY, false)
    fun savePerTodoNotify(ctx: Context, enabled: Boolean) {
        sp(ctx).edit().putBoolean(KEY_PER_TODO_NOTIFY, enabled).apply()
    }

    /** 是否允许连续三次点击待办卡片勾选完成；关闭时只能点左侧方框。 */
    fun tripleTapCheck(ctx: Context): Boolean = sp(ctx).getBoolean(KEY_TRIPLE_TAP_CHECK, false)
    fun saveTripleTapCheck(ctx: Context, enabled: Boolean) {
        sp(ctx).edit().putBoolean(KEY_TRIPLE_TAP_CHECK, enabled).apply()
    }

    /** 基准日：首次运行必须选择；早于该日的聊天记录与待办不与服务端同步。 */
    fun baseDate(ctx: Context): String = sp(ctx).getString(KEY_BASE_DATE, "") ?: ""
    fun baseDateConfirmed(ctx: Context): Boolean = baseDate(ctx).isNotBlank()
    fun saveBaseDate(ctx: Context, value: String) {
        sp(ctx).edit().putString(KEY_BASE_DATE, value.trim()).apply()
    }

    fun caAsset(ctx: Context): String = server(ctx).optString("ca_pem_asset", "ca.crt")
    fun p12Asset(ctx: Context): String = server(ctx).optString("p12_asset", "phone-client.p12")
    fun connectTimeoutMs(ctx: Context): Int = server(ctx).optInt("connect_timeout_ms", 3000)
    fun readTimeoutMs(ctx: Context): Int = server(ctx).optInt("read_timeout_ms", 8000)
    fun syncIntervalMin(ctx: Context): Int = server(ctx).optInt("sync_interval_min", 5)
    fun syncCursor(ctx: Context): Long = sp(ctx).getLong("server_since_seq", 0L)
    fun setSyncCursor(ctx: Context, seq: Long) {
        sp(ctx).edit().putLong("server_since_seq", seq).apply()
    }
    fun syncTs(ctx: Context): Double =
        java.lang.Double.longBitsToDouble(sp(ctx).getLong("server_since_ts", 0L))
    fun setSyncTs(ctx: Context, ts: Double) {
        sp(ctx).edit().putLong("server_since_ts", java.lang.Double.doubleToRawLongBits(ts)).apply()
    }
    fun lastServerStatus(ctx: Context): String = sp(ctx).getString("last_server_status", "未检测") ?: "未检测"
    fun setLastServerStatus(ctx: Context, status: String) {
        sp(ctx).edit().putString("last_server_status", status.take(120)).apply()
    }

    fun saveServerSettings(ctx: Context, url: String, clientId: String, p12Password: String, enabled: Boolean) {
        val ed = sp(ctx).edit()
            .putString(KEY_SERVER_URL, url.trim().ifEmpty { DEFAULT_SERVER_URL })
            .putString(KEY_SERVER_CLIENT_ID, clientId.trim().ifEmpty { DEFAULT_CLIENT_ID })
            .putBoolean(KEY_SERVER_ENABLED, enabled)
        val pwd = p12Password.trim()
        if (pwd.isEmpty()) ed.remove(KEY_P12_PASSWORD)   // 留空则清除本机保存的口令
        else ed.putString(KEY_P12_PASSWORD, pwd)
        ed.apply()
    }
}
