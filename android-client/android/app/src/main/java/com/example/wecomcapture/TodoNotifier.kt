package com.example.wecomcapture

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import java.util.Locale

/**
 * 手机端通知栏：可在「汇总为一条」与「每个待办单独一条」之间切换，完成/删除后对应通知自动消失。
 * 与电脑端通过服务端 seen_seq 协同：任一端查看后另一端也清除提示。
 */
object TodoNotifier {
    private const val CHANNEL_ID = "todo_reminders"
    private const val SUMMARY_ID = 1001
    private const val NEW_ID = 1002
    private const val PER_TODO_BASE_ID = 200000
    private const val PREFS = "wecom_todo_notify_ids"
    private const val KEY_IDS = "ids"
    private const val MAX_LINES = 15

    fun ensureChannel(ctx: Context) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val nm = ctx.getSystemService(NotificationManager::class.java) ?: return
        if (nm.getNotificationChannel(CHANNEL_ID) != null) return
        val ch = NotificationChannel(CHANNEL_ID, "待办提醒", NotificationManager.IMPORTANCE_DEFAULT)
        ch.description = "常驻显示未完成待办，并在收到新待办时提示"
        nm.createNotificationChannel(ch)
    }

    fun hasPermission(ctx: Context): Boolean =
        Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU ||
            ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS) ==
                PackageManager.PERMISSION_GRANTED

    private fun openIntent(ctx: Context): PendingIntent {
        val i = Intent(ctx, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        return PendingIntent.getActivity(
            ctx, 0, i,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
    }

    private fun lineOf(t: TodoItem): String =
        if (t.dueTime.isNotBlank()) "${t.dueTime} ${t.text}" else t.text

    /** 按当前展示方式刷新通知：汇总一条或每个待办单独一条；全部完成时取消通知。 */
    fun refreshSummary(ctx: Context, todos: List<TodoItem>) {
        ensureChannel(ctx)
        if (!hasPermission(ctx)) return
        val pending = todos.filter { !it.done && !it.deleted && it.text.isNotBlank() }
        val nm = NotificationManagerCompat.from(ctx)
        if (AppPrefs.perTodoNotify(ctx)) {
            try { nm.cancel(SUMMARY_ID) } catch (_: SecurityException) { }
            refreshPerTodo(ctx, pending)
            return
        }
        // 切回汇总时清掉此前逐条通知
        try {
            for (id in savedIds(ctx)) nm.cancel(id)
        } catch (_: SecurityException) { }
        saveIds(ctx, emptySet())
        if (pending.isEmpty()) {
            nm.cancel(SUMMARY_ID)
            return
        }
        val style = NotificationCompat.InboxStyle()
            .setSummaryText("共 ${pending.size} 条待办")
        for (t in pending.take(MAX_LINES)) style.addLine(lineOf(t))
        if (pending.size > MAX_LINES) style.addLine("…还有 ${pending.size - MAX_LINES} 条")
        val n = NotificationCompat.Builder(ctx, CHANNEL_ID)
            .setSmallIcon(R.mipmap.ic_launcher)
            .setContentTitle("待办事项（${pending.size}）")
            .setContentText(lineOf(pending.first()))
            .setStyle(style)
            .setContentIntent(openIntent(ctx))
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setPriority(NotificationCompat.PRIORITY_DEFAULT)
            .build()
        try {
            nm.notify(SUMMARY_ID, n)
        } catch (_: SecurityException) {
        }
    }

    /** 逐条通知：每个未完成待办一条常驻通知，完成/删除后按记录取消对应通知。 */
    private fun refreshPerTodo(ctx: Context, pending: List<TodoItem>) {
        val nm = NotificationManagerCompat.from(ctx)
        val ids = HashSet<Int>()
        try {
            for (t in pending) {
                val id = perTodoId(t)
                ids.add(id)
                val title = if (t.dueTime.isNotBlank()) "待办 · ${t.dueTime}" else "待办提醒"
                val meta = sortMeta(t)
                val n = NotificationCompat.Builder(ctx, CHANNEL_ID)
                    .setSmallIcon(R.mipmap.ic_launcher)
                    .setContentTitle(title)
                    .setContentText(t.text)
                    .setStyle(NotificationCompat.BigTextStyle().bigText(t.displayText))
                    .setContentIntent(openIntent(ctx))
                    .setOngoing(true)
                    .setOnlyAlertOnce(true)
                    .setWhen(meta.second)
                    .setShowWhen(false)
                    .setSortKey(meta.first)
                    .setPriority(NotificationCompat.PRIORITY_DEFAULT)
                    .build()
                nm.notify(id, n)
            }
            for (old in savedIds(ctx)) {
                if (old !in ids) nm.cancel(old)
            }
            saveIds(ctx, ids)
        } catch (_: SecurityException) { }
    }

    /**
     * 逐条通知排序键：与待办列表一致（有完成时间的在前且降序，其余按采集时间降序）。
     * sortKey 字典序越小越靠前，系统按它而非 notify 调用顺序排列通知。
     */
    private fun sortMeta(t: TodoItem): Pair<String, Long> {
        val due = TimeUtil.parseDue(t.dueTime)
        val ts = due ?: TimeUtil.parse(t.time) ?: 0L
        val group = if (due != null) "0" else "1"
        return (group + String.format(Locale.US, "%013d", Long.MAX_VALUE - ts)) to ts
    }

    private fun perTodoId(t: TodoItem): Int =
        PER_TODO_BASE_ID + kotlin.math.abs(t.localMark.hashCode() % 100000)

    private fun savedIds(ctx: Context): Set<Int> {
        val raw = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(KEY_IDS, "") ?: ""
        if (raw.isBlank()) return emptySet()
        return raw.split(',').mapNotNull { it.trim().toIntOrNull() }.toSet()
    }

    private fun saveIds(ctx: Context, ids: Set<Int>) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .edit().putString(KEY_IDS, ids.joinToString(",")).apply()
    }

    /** 收到新待办时瞬时提示（自动消失）；逐条模式下每条待办已有独立通知，不再叠加汇总提示。 */
    fun notifyNew(ctx: Context, newItems: List<TodoItem>) {
        ensureChannel(ctx)
        if (!hasPermission(ctx) || newItems.isEmpty() || AppPrefs.perTodoNotify(ctx)) return
        val first = newItems.first()
        val text = if (newItems.size == 1) lineOf(first)
                   else "${lineOf(first)} 等 ${newItems.size} 条"
        val n = NotificationCompat.Builder(ctx, CHANNEL_ID)
            .setSmallIcon(R.mipmap.ic_launcher)
            .setContentTitle("新增 ${newItems.size} 条待办")
            .setContentText(text)
            .setAutoCancel(true)
            .setContentIntent(openIntent(ctx))
            .setPriority(NotificationCompat.PRIORITY_DEFAULT)
            .build()
        try {
            NotificationManagerCompat.from(ctx).notify(NEW_ID, n)
        } catch (_: SecurityException) {
        }
    }

    /** 用户查看待办后清除瞬时提示。 */
    fun clearNewAlert(ctx: Context) {
        try {
            NotificationManagerCompat.from(ctx).cancel(NEW_ID)
        } catch (_: SecurityException) {
        }
    }
}
