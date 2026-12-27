package com.example.wecomcapture

import android.Manifest
import android.content.ContentValues
import android.content.Context
import android.content.pm.PackageManager
import android.provider.CalendarContract
import androidx.core.content.ContextCompat

/**
 * 把待办手动添加到 Android 系统日历；完成或删除待办时移除对应日历事件。
 * 事件描述中写入「【待办标记】mark」用于精确查重与删除，不依赖标题匹配。
 */
object CalendarSync {
    private const val MARK_TAG = "【待办标记】"
    private const val DURATION_MS = 30 * 60 * 1000L

    fun hasPermission(ctx: Context): Boolean =
        ContextCompat.checkSelfPermission(ctx, Manifest.permission.WRITE_CALENDAR) ==
            PackageManager.PERMISSION_GRANTED &&
            ContextCompat.checkSelfPermission(ctx, Manifest.permission.READ_CALENDAR) ==
            PackageManager.PERMISSION_GRANTED

    private fun writableCalendarId(ctx: Context): Long? {
        val uri = CalendarContract.Calendars.CONTENT_URI
        val proj = arrayOf(
            CalendarContract.Calendars._ID,
            CalendarContract.Calendars.CALENDAR_ACCESS_LEVEL,
            CalendarContract.Calendars.VISIBLE
        )
        val sel = "${CalendarContract.Calendars.VISIBLE} = 1 AND " +
            "${CalendarContract.Calendars.CALENDAR_ACCESS_LEVEL} >= 500"
        val c = ctx.contentResolver.query(uri, proj, sel, null, null) ?: return null
        return try {
            if (c.moveToFirst()) c.getLong(c.getColumnIndex(CalendarContract.Calendars._ID)) else null
        } catch (_: Exception) {
            null
        } finally {
            c.close()
        }
    }

    private fun findEventId(ctx: Context, mark: String): Long? {
        if (mark.isBlank()) return null
        val sel = "${CalendarContract.Events.DESCRIPTION} LIKE ? AND ${CalendarContract.Events.DELETED} = 0"
        val args = arrayOf("%$MARK_TAG$mark%")
        val c = ctx.contentResolver.query(
            CalendarContract.Events.CONTENT_URI,
            arrayOf(CalendarContract.Events._ID), sel, args, null
        ) ?: return null
        return try {
            if (c.moveToFirst()) c.getLong(0) else null
        } catch (_: Exception) {
            null
        } finally {
            c.close()
        }
    }

    /** 返回 (是否成功, 提示文案)。无 due_time 时用采集时间，并告知用户。 */
    fun addTodo(ctx: Context, t: TodoItem): Pair<Boolean, String> {
        if (!hasPermission(ctx)) return false to "请先授予日历权限"
        val calId = writableCalendarId(ctx) ?: return false to "未找到可写日历，请先在系统日历添加账号"
        val mark = t.localMark
        if (findEventId(ctx, mark) != null) return false to "该待办已在日历中"

        val fromDue = t.dueTime.isNotBlank()
        val timeBase = if (fromDue) t.dueTime else t.time
        val start = TimeUtil.parse(timeBase) ?: System.currentTimeMillis()
        val cv = ContentValues().apply {
            put(CalendarContract.Events.CALENDAR_ID, calId)
            put(CalendarContract.Events.TITLE, t.text)
            put(CalendarContract.Events.DESCRIPTION,
                "$MARK_TAG$mark\n来源：${t.source}\n采集时间：${t.time}")
            put(CalendarContract.Events.DTSTART, start)
            put(CalendarContract.Events.DTEND, start + DURATION_MS)
            put(CalendarContract.Events.EVENT_TIMEZONE, java.util.TimeZone.getDefault().id)
        }
        return try {
            val uri = ctx.contentResolver.insert(CalendarContract.Events.CONTENT_URI, cv)
            if (uri != null) {
                val tip = if (fromDue) "已添加到日历（${t.dueTime}）"
                          else "已添加到日历（无完成时间，按采集时间 ${t.time}）"
                true to tip
            } else false to "日历添加失败"
        } catch (_: Exception) {
            false to "日历添加失败，请检查日历权限"
        }
    }

    fun removeTodo(ctx: Context, t: TodoItem) {
        if (!hasPermission(ctx)) return
        val id = findEventId(ctx, t.localMark) ?: return
        try {
            ctx.contentResolver.delete(
                CalendarContract.Events.CONTENT_URI,
                "${CalendarContract.Events._ID} = ?",
                arrayOf(id.toString())
            )
        } catch (_: Exception) {
        }
    }
}
