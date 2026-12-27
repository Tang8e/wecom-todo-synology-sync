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

/**
 * 手机端通知栏：常驻汇总列表（完成/删除后自动消失）+ 新待办瞬时提示。
 * 与电脑端通过服务端 seen_seq 协同：任一端查看后另一端也清除提示。
 */
object TodoNotifier {
    private const val CHANNEL_ID = "todo_reminders"
    private const val SUMMARY_ID = 1001
    private const val NEW_ID = 1002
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

    /** 刷新常驻汇总：只列未完成且未删除的待办；全部完成时取消通知。 */
    fun refreshSummary(ctx: Context, todos: List<TodoItem>) {
        ensureChannel(ctx)
        if (!hasPermission(ctx)) return
        val pending = todos.filter { !it.done && !it.deleted && it.text.isNotBlank() }
        val nm = NotificationManagerCompat.from(ctx)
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

    /** 收到新待办时瞬时提示（自动消失）；常驻汇总由 refreshSummary 另行刷新。 */
    fun notifyNew(ctx: Context, newItems: List<TodoItem>) {
        ensureChannel(ctx)
        if (!hasPermission(ctx) || newItems.isEmpty()) return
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
