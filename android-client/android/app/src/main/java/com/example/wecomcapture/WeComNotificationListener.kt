package com.example.wecomcapture

import android.app.Notification
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification

class WeComNotificationListener : NotificationListenerService() {

    override fun onListenerConnected() {
        super.onListenerConnected()
        connected = true
        AliveMonitor.noteEvent(applicationContext, "通知监听已绑定")
    }

    override fun onListenerDisconnected() {
        connected = false
        AliveMonitor.noteEvent(applicationContext, "通知监听已断开（可能被系统关闭或强停）")
        super.onListenerDisconnected()
    }

    override fun onDestroy() {
        connected = false
        super.onDestroy()
    }

    override fun onNotificationPosted(sbn: StatusBarNotification) {
        if (sbn.packageName != "com.tencent.wework") return
        val extras = sbn.notification.extras ?: return
        val title = extras.getCharSequence(Notification.EXTRA_TITLE)?.toString()?.trim() ?: ""
        val raw = (extras.getCharSequence(Notification.EXTRA_BIG_TEXT)
            ?: extras.getCharSequence(Notification.EXTRA_TEXT))?.toString()?.trim() ?: ""
        if (raw.length < 2) return

        // 群通知常带「发送人：正文」前缀，拆出发送人后与电脑端原始消息字段对齐
        val (sender, text) = splitSender(raw)
        if (text.length < 2) return
        // 自己发的消息不采集（与无障碍右气泡过滤一致）
        if (sender.isNotBlank() && sender in AppPrefs.selfNames(applicationContext)) return
        val captureTime = TimeUtil.now()
        val notifyTime = TimeUtil.format(sbn.postTime)
        val time = CaptureItem.resolveTime(captureTime, notifyTime)
        CapturePipeline.enqueue(applicationContext, listOf(
            CaptureItem(
                channel = "notification",
                text = text,
                sourceHint = title,
                senderHint = sender,
                time = time,
                captureTime = captureTime,
                notifyTime = notifyTime
            )
        ))
    }

    companion object {
        /** 供后台存活心跳判断通知通道是否处于绑定状态。 */
        @Volatile var connected = false
        private val SENDER_PREFIX = Regex("^([^：:]{1,20})[：:]\\s*(.+)$")

        fun splitSender(raw: String): Pair<String, String> {
            val m = SENDER_PREFIX.find(raw.trim()) ?: return "" to raw.trim()
            val prefix = m.groupValues[1].trim()
            // 排除明显是正文里的冒号（如「通知：xxx」「提醒：xxx」）
            if (prefix.matches(Regex(".*[。？！?!，,；;].*"))) return "" to raw.trim()
            return prefix to m.groupValues[2].trim()
        }
    }
}
