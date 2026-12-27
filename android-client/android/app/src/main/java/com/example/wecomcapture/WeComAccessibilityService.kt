package com.example.wecomcapture

import android.accessibilityservice.AccessibilityService
import android.os.Handler
import android.os.Looper
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import java.util.LinkedHashSet

/** 无障碍屏幕文字采集：只取屏幕文字，时间按「采集时间 + 通知时间对比」决定。 */
class WeComAccessibilityService : AccessibilityService() {

    private val handler = Handler(Looper.getMainLooper())
    private val seen = LinkedHashSet<String>()
    private var pending: Runnable? = null

    companion object {
        private const val PACKAGE = "com.tencent.wework"
        private const val DEBOUNCE_MS = 400L
        private const val MAX_SEEN = 800
        private val UI_NOISE = setOf(
            "发送", "返回", "消息", "通讯录", "工作台", "我", "取消", "确定", "搜索",
            "更多", "语音", "图片", "表情", "文件", "相册", "拍摄", "收藏", "红包",
            "转账", "聊天记录", "按住 说话", "输入消息", "未读", "已读", "全部",
            "待办", "日程", "邮件", "文档", "微盘", "审批", "打卡", "汇报", "设置"
        )
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent) {
        if (event.packageName?.toString() != PACKAGE) return
        pending?.let { handler.removeCallbacks(it) }
        val task = Runnable { collectVisibleText() }
        pending = task
        handler.postDelayed(task, DEBOUNCE_MS)
    }

    override fun onInterrupt() {}

    override fun onDestroy() {
        pending?.let { handler.removeCallbacks(it) }
        super.onDestroy()
    }

    private fun collectVisibleText() {
        val root = rootInActiveWindow ?: return
        val texts = ArrayList<String>()
        dfs(root, texts, 0)
        if (texts.isEmpty()) return

        val sourceHint = texts.firstOrNull { it.length in 2..30 && !it.contains("。") } ?: ""
        val captureTime = TimeUtil.now()
        val store = LocalStore(applicationContext)
        val notifyTimes = store.notifyTimeMap()
        val batch = ArrayList<CaptureItem>()
        for (t in texts) {
            if (t.length !in 3..1000) continue
            if (t in UI_NOISE) continue
            if (t.all { !it.isLetterOrDigit() }) continue
            if (t.matches(Regex("[0-9\\s:：/\\-]+"))) continue
            var isNew = false
            synchronized(seen) {
                if (seen.add(t)) {
                    while (seen.size > MAX_SEEN) {
                        val first = seen.iterator().next()
                        seen.remove(first)
                    }
                    isNew = true
                }
            }
            if (!isNew) continue
            val notifyTime = notifyTimes[store.contentKey(t)] ?: ""
            val time = CaptureItem.resolveTime(captureTime, notifyTime)
            batch.add(CaptureItem(
                channel = "accessibility",
                text = t,
                sourceHint = sourceHint,
                senderHint = "",
                time = time,
                captureTime = captureTime,
                notifyTime = notifyTime
            ))
        }
        if (batch.isNotEmpty()) {
            CapturePipeline.enqueue(applicationContext, batch)
        }
    }

    private fun dfs(node: AccessibilityNodeInfo?, out: MutableList<String>, depth: Int) {
        if (node == null || depth > 24) return
        val text = node.text?.toString()?.trim()
        if (!text.isNullOrEmpty() && node.isVisibleToUser) {
            out.add(text)
        }
        for (i in 0 until node.childCount) {
            dfs(node.getChild(i), out, depth + 1)
        }
    }
}
