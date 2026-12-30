package com.example.wecomcapture

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.Process

/**
 * 后台存活诊断：每 2 分钟写一条心跳，并记录进程启动、服务断开、息屏/亮屏/解锁。
 * 心跳中断的时间点即进程或服务被系统停止的时间；重启后的「距上次心跳」可直接看出中断时长。
 * 仅写诊断日志，不启动前台服务、不改变采集逻辑。
 */
object AliveMonitor {
    private const val HEARTBEAT_MS = 120_000L
    private const val PREFS = "wecom_alive_prefs"
    private const val KEY_LAST_BEAT = "last_beat_ms"

    private val handler = Handler(Looper.getMainLooper())
    private var running = false
    private var receiver: BroadcastReceiver? = null
    @Volatile private var screenOn = true

    private val beatTask = object : Runnable {
        override fun run() {
            beat()
            handler.removeCallbacks(this)
            handler.postDelayed(this, HEARTBEAT_MS)
        }
    }

    /** 进程/入口首次启动：给出距上次心跳的间隔，便于定位被杀时段。 */
    @Synchronized
    fun noteBoot(ctx: Context, tag: String) {
        val app = ctx.applicationContext
        val gap = lastGapMin(app)
        val first = !running
        ensureStarted(app)
        note(app, if (first) "$tag pid=${Process.myPid()} 距上次心跳=${gap}分钟" else tag)
    }

    /** 服务连接/断开、息屏等事件记录。 */
    @Synchronized
    fun noteEvent(ctx: Context, tag: String) {
        val app = ctx.applicationContext
        ensureStarted(app)
        note(app, tag)
    }

    private fun ensureStarted(app: Context) {
        if (running) return
        running = true
        aliveContext = app
        val r = object : BroadcastReceiver() {
            override fun onReceive(c: Context, intent: Intent) {
                when (intent.action) {
                    Intent.ACTION_SCREEN_OFF -> { screenOn = false; note(app, "息屏") }
                    Intent.ACTION_SCREEN_ON -> { screenOn = true; note(app, "亮屏") }
                    Intent.ACTION_USER_PRESENT -> note(app, "解锁")
                }
            }
        }
        val filter = IntentFilter().apply {
            addAction(Intent.ACTION_SCREEN_OFF)
            addAction(Intent.ACTION_SCREEN_ON)
            addAction(Intent.ACTION_USER_PRESENT)
        }
        try {
            app.registerReceiver(r, filter)
            receiver = r
        } catch (_: Exception) { }
        handler.postDelayed(beatTask, HEARTBEAT_MS)
    }

    private fun beat() {
        val app = aliveContext ?: return
        val gap = lastGapMin(app)
        val pm = app.getSystemService(Context.POWER_SERVICE) as? PowerManager
        val battery = if (pm != null && pm.isIgnoringBatteryOptimizations(app.packageName)) "白名单" else "未豁免"
        val a11y = if (!WeComAccessibilityService.connected) "未连接" else "运行中"
        val notify = if (WeComNotificationListener.connected) "已绑定" else "未绑定"
        note(app, "心跳 pid=${Process.myPid()} 无障碍=$a11y 通知=$notify 电池=$battery 距上次=${gap}分钟")
        writeLastBeat(app, System.currentTimeMillis())
    }

    /** 心跳所在的进程上下文：由首次 ensureStarted 的调用方传入。 */
    @Volatile private var aliveContext: Context? = null

    private fun setContext(app: Context) {
        if (aliveContext == null) aliveContext = app
    }

    private fun note(app: Context, tag: String) {
        setContext(app)
        try {
            LocalStore(app).appendLog("[alive] $tag 屏=${if (screenOn) "亮" else "灭"}")
        } catch (_: Exception) { }
    }

    private fun lastGapMin(app: Context): Int {
        val last = prefs(app).getLong(KEY_LAST_BEAT, 0L)
        return if (last <= 0L) -1 else ((System.currentTimeMillis() - last) / 60_000L).toInt()
    }

    private fun writeLastBeat(app: Context, now: Long) {
        prefs(app).edit().putLong(KEY_LAST_BEAT, now).apply()
    }

    private fun prefs(app: Context) = app.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
}
