package com.example.wecomcapture

import android.content.Context
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.URL
import java.util.concurrent.atomic.AtomicBoolean
import javax.net.ssl.HttpsURLConnection

/**
 * 手机端 SSE 长连接：仅在前台运行，服务端待办/状态/已查看变更时即时触发同步。
 * 复用 mTLS 证书；服务端 25 秒注释心跳，读超时 75 秒，断线 2 秒后自动重连并补同步。
 */
object SseClient {
    private val running = AtomicBoolean(false)
    private var conn: HttpsURLConnection? = null
    private var worker: Thread? = null

    fun start(ctx: Context) {
        if (!running.compareAndSet(false, true)) return
        val app = ctx.applicationContext
        Thread({
            while (running.get()) {
                try { Thread.sleep(60_000) } catch (_: InterruptedException) { break }
                if (!running.get()) break
                try { SyncClient.probe(app) } catch (_: Exception) { }
            }
        }, "wecom-sse-keepalive").apply { isDaemon = true }.start()
        worker = Thread({
            while (running.get()) {
                try {
                    val base = AppPrefs.serverBaseUrl(app).trim().trimEnd('/')
                    if (!AppPrefs.serverEnabled(app) || !base.startsWith("https://")) {
                        Thread.sleep(2000)
                        continue
                    }
                    val c = URL(base + "/api/events?since_seq=" + AppPrefs.syncCursor(app))
                        .openConnection() as HttpsURLConnection
                    conn = c
                    c.connectTimeout = AppPrefs.connectTimeoutMs(app)
                    c.readTimeout = 75000
                    c.sslSocketFactory = SyncClient.sslContext(app).socketFactory
                    c.hostnameVerifier = HttpsURLConnection.getDefaultHostnameVerifier()
                    val code = c.responseCode
                    if (code == 404 || code == 501) {
                        // 服务端尚未更新到支持 SSE 的版本，长退避省电
                        Thread.sleep(300_000)
                        continue
                    }
                    if (code >= 400) {
                        Thread.sleep(10_000)
                        continue
                    }
                    val reader = BufferedReader(InputStreamReader(c.inputStream, Charsets.UTF_8))
                    // 首次连接或重连后先补同步，防止断线期间漏事件
                    SyncCoordinator.syncAsync(app)
                    while (running.get()) {
                        val line = reader.readLine() ?: break
                        if (line.startsWith("data:")) SyncCoordinator.syncAsync(app)
                    }
                } catch (_: Exception) {
                } finally {
                    try { conn?.disconnect() } catch (_: Exception) { }
                    conn = null
                }
                if (running.get()) Thread.sleep(2000)
            }
        }, "wecom-sse").apply { isDaemon = true }
        worker?.start()
    }

    fun stop() {
        running.set(false)
        try { conn?.disconnect() } catch (_: Exception) { }
        conn = null
    }
}
