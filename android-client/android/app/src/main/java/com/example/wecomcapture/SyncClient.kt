package com.example.wecomcapture

import android.content.Context
import org.json.JSONObject
import java.io.ByteArrayInputStream
import java.io.OutputStream
import java.net.URL
import java.security.KeyStore
import java.security.SecureRandom
import java.security.cert.CertPathValidator
import java.security.cert.CertificateFactory
import java.security.cert.PKIXParameters
import java.security.cert.TrustAnchor
import java.security.cert.X509Certificate
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.KeyManagerFactory
import javax.net.ssl.SSLContext
import javax.net.ssl.X509TrustManager

/**
 * 手机端 ↔ 群晖服务端 mTLS HTTPS 同步客户端（仅用 JDK/Android 自带 API）。
 *
 * 双向证书认证：
 * - 用 assets/ca.crt 校验服务端证书链与主机名（SAN 需包含群晖 IP/域名）；
 * - 用 assets/phone-client.p12 作为客户端证书提交给服务端校验；
 * - 所有聊天记录与待办均经 TLS 1.2+ 加密传输。
 */
object SyncClient {
    data class Result(val ok: Boolean, val message: String, val data: JSONObject? = null)

    @Volatile
    private var cachedSsl: SSLContext? = null

    fun clearSslCache() { cachedSsl = null }

    fun sslContext(ctx: Context): SSLContext {
        cachedSsl?.let { return it }
        val caBytes = ctx.assets.open(AppPrefs.caAsset(ctx)).use { it.readBytes() }
        val ca = CertificateFactory.getInstance("X.509")
            .generateCertificate(ByteArrayInputStream(caBytes)) as X509Certificate
        val trust = object : X509TrustManager {
            override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) {}
            override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) {
                require(!chain.isNullOrEmpty()) { "服务端未返回证书" }
                val params = PKIXParameters(setOf(TrustAnchor(ca, null)))
                params.isRevocationEnabled = false
                val certPath = CertificateFactory.getInstance("X.509").generateCertPath(chain.toList())
                CertPathValidator.getInstance("PKIX").validate(certPath, params)
            }
            override fun getAcceptedIssuers(): Array<X509Certificate> = arrayOf(ca)
        }
        val pwd = AppPrefs.p12Password(ctx)
        val p12Bytes = ctx.assets.open(AppPrefs.p12Asset(ctx)).use { it.readBytes() }
        val ks = KeyStore.getInstance("PKCS12")
        ks.load(ByteArrayInputStream(p12Bytes), pwd.toCharArray())
        val kmf = KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm())
        kmf.init(ks, pwd.toCharArray())
        val ssl = SSLContext.getInstance("TLSv1.2")
        ssl.init(kmf.keyManagers, arrayOf(trust), SecureRandom())
        cachedSsl = ssl
        return ssl
    }

    private fun request(ctx: Context, method: String, path: String, body: JSONObject? = null,
                        connectTimeout: Int = AppPrefs.connectTimeoutMs(ctx),
                        readTimeout: Int = AppPrefs.readTimeoutMs(ctx)): Result {
        val base = AppPrefs.serverBaseUrl(ctx).trim().trimEnd('/')
        if (!base.startsWith("https://")) return Result(false, "群晖地址必须以 https:// 开头")
        val conn = URL(base + path).openConnection() as HttpsURLConnection
        conn.requestMethod = method
        conn.connectTimeout = connectTimeout
        conn.readTimeout = readTimeout
        conn.sslSocketFactory = sslContext(ctx).socketFactory
        conn.hostnameVerifier = HttpsURLConnection.getDefaultHostnameVerifier()
        conn.setRequestProperty("Content-Type", "application/json; charset=utf-8")
        body?.let { conn.doOutput = true }
        return try {
            body?.let { json ->
                conn.outputStream.use { os: OutputStream ->
                    os.write(json.toString().toByteArray(Charsets.UTF_8))
                    os.flush()
                }
            }
            val code = conn.responseCode
            val resp = (if (code >= 400) conn.errorStream else conn.inputStream)
                ?.bufferedReader(Charsets.UTF_8)?.use { it.readText() } ?: ""
            if (code != 200) {
                val msg = try {
                    JSONObject(resp).optString("error", "")
                } catch (_: Exception) {
                    ""
                }
                return Result(false, "HTTP $code ${msg.take(80)}")
            }
            Result(true, "OK", JSONObject(resp))
        } catch (e: Exception) {
            Result(false, describe(e))
        } finally {
            conn.disconnect()
        }
    }

    fun probe(ctx: Context): Result =
        request(ctx, "GET", "/api/health",
            connectTimeout = AppPrefs.connectTimeoutMs(ctx),
            readTimeout = AppPrefs.connectTimeoutMs(ctx))

    fun push(ctx: Context, messages: List<CaptureItem>): Result {
        val baseDate = AppPrefs.baseDate(ctx)
        val arr = org.json.JSONArray()
        for (m in messages) {
            if (baseDate.isNotBlank() && m.date.isNotBlank() && m.date < baseDate) continue
            arr.put(m.toServerJson(AppPrefs.clientId(ctx)))
        }
        val body = JSONObject()
            .put("client_id", AppPrefs.clientId(ctx))
            .put("base_date", baseDate)
            .put("messages", arr)
        return request(ctx, "POST", "/api/messages", body)
    }

    fun sync(ctx: Context, sinceSeq: Long, sinceTs: Double): Result {
        val path = "/api/sync?since_seq=$sinceSeq&since_ts=$sinceTs&client_id=" +
            java.net.URLEncoder.encode(AppPrefs.clientId(ctx), "UTF-8") +
            "&base_date=" + java.net.URLEncoder.encode(AppPrefs.baseDate(ctx), "UTF-8")
        return request(ctx, "GET", path)
    }

    fun postManualTodo(ctx: Context, todo: TodoItem): Result {
        val body = JSONObject()
            .put("client_id", AppPrefs.clientId(ctx))
            .put("mark", todo.localMark)
            .put("text", todo.text)
            .put("source", todo.source.ifBlank { "手动添加" })
            .put("time", todo.time)
            .put("date", todo.date)
            .put("due_time", todo.dueTime)
        return request(ctx, "POST", "/api/todos/manual", body)
    }

    fun postDone(ctx: Context, mark: String, done: Boolean): Result =
        request(ctx, "POST", "/api/todos/state", JSONObject()
            .put("client_id", AppPrefs.clientId(ctx))
            .put("mark", mark)
            .put("done", done)
            .put("base_date", AppPrefs.baseDate(ctx)))

    /** 统一推送勾选/编辑/完成时间/软删除与恢复。 */
    fun postTodoUpdate(ctx: Context, mark: String, fields: JSONObject): Result {
        val body = JSONObject()
            .put("client_id", AppPrefs.clientId(ctx))
            .put("mark", mark)
            .put("base_date", AppPrefs.baseDate(ctx))
        val it = fields.keys()
        while (it.hasNext()) {
            val k = it.next()
            if (k == "state_changed_at") {
                body.put("state_changed_at", fields.optDouble(k, 0.0))
            } else if (k != "ts") {
                body.put(k, fields.opt(k))
            }
        }
        return request(ctx, "POST", "/api/todos/update", body)
    }

    /** 同步前上传本机全部待办内容与状态及最后状态变动时间，由服务端按时间合并账本。 */
    fun pushTodosSync(ctx: Context, todos: List<TodoItem>): Result {
        val arr = org.json.JSONArray()
        for (t in todos) arr.put(t.toJson())
        return request(ctx, "POST", "/api/todos/sync", JSONObject()
            .put("client_id", AppPrefs.clientId(ctx))
            .put("base_date", AppPrefs.baseDate(ctx))
            .put("todos", arr))
    }

    /** 上报已查看进度：任一端查看后，另一端据此清除新待办提示。 */
    fun postSeen(ctx: Context, seq: Long): Result =
        request(ctx, "POST", "/api/seen", JSONObject()
            .put("client_id", AppPrefs.clientId(ctx))
            .put("seq", seq)
            .put("base_date", AppPrefs.baseDate(ctx)))

    /** 服务端重建后回推本地已有待办（按 mark 合并，保留勾选/编辑状态）。 */
    fun restoreTodos(ctx: Context, todos: List<TodoItem>): Result {
        val arr = org.json.JSONArray()
        for (t in todos) arr.put(t.toJson())
        return request(ctx, "POST", "/api/todos/restore", JSONObject()
            .put("client_id", AppPrefs.clientId(ctx))
            .put("base_date", AppPrefs.baseDate(ctx))
            .put("todos", arr))
    }

    /** 通过服务端查询 DeepSeek 余额（只读，不计费，APK 内无需放明文 Key）。 */
    fun balance(ctx: Context): Result = request(ctx, "GET", "/api/balance")

    private fun describe(e: Exception): String = when (e) {
        is java.net.SocketTimeoutException -> "连接超时"
        is javax.net.ssl.SSLHandshakeException -> "证书校验失败（检查 ca.crt / 客户端证书 / 群晖 IP）"
        is javax.net.ssl.SSLException -> "TLS 连接异常：${(e.message ?: "").take(60)}"
        is java.net.UnknownHostException -> "无法解析群晖地址"
        is java.io.FileNotFoundException -> "缺少内置证书文件 ca.crt 或 phone-client.p12"
        else -> "${e.javaClass.simpleName}: ${(e.message ?: "").take(80)}"
    }
}
