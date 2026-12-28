package com.example.wecomcapture

import android.accessibilityservice.AccessibilityService
import android.os.Handler
import android.os.Looper
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import android.view.accessibility.AccessibilityWindowInfo
import java.util.LinkedHashSet

/** 无障碍屏幕文字采集：只取屏幕文字，时间按「采集时间 + 通知时间对比」决定。 */
class WeComAccessibilityService : AccessibilityService() {

    private val handler = Handler(Looper.getMainLooper())
    private val seen = LinkedHashSet<String>()
    private val eventTexts = LinkedHashSet<String>()
    /** 部分机型 rootInActiveWindow 为 null，改由事件源向上取根并缓存。 */
    private var eventRoot: AccessibilityNodeInfo? = null
    private var pending: Runnable? = null
    private var eventCount = 0L
    private var lastDiagMs = 0L

    companion object {
        private const val PACKAGE = "com.tencent.wework"
        private const val DEBOUNCE_MS = 400L
        private const val MAX_SEEN = 800
        /** 服务是否真正被系统连接，供界面区分「开关已开」与「受限设置拦截/未连接」。 */
        @Volatile var connected = false
        private val UI_NOISE = setOf(
            "发送", "返回", "消息", "通讯录", "工作台", "我", "取消", "确定", "搜索",
            "更多", "语音", "图片", "表情", "文件", "相册", "拍摄", "收藏", "红包",
            "转账", "聊天记录", "按住 说话", "输入消息", "未读", "已读", "全部",
            "待办", "日程", "邮件", "文档", "微盘", "审批", "打卡", "汇报", "设置",
            "企业微信", "智能助理", "快捷操作", "记录面聊",
            "聊天信息", "群公告", "群成员", "输入聊天信息"
        )
        /** 框架自动合成的控件描述，如「更多，按钮」「智能助理，按钮」。 */
        private val UI_CONTROL_DESC = Regex("^.{1,16}[，,]\\s*(按钮|开关|复选框|单选框|编辑框|图像按钮)$")
        /** 群名带人数后缀，如「一年级数学交流群(14)」。 */
        private val GROUP_TITLE = Regex("^.+[（(]\\d+[)）]$")
    }

    override fun onServiceConnected() {
        super.onServiceConnected()
        connected = true
        LocalStore(applicationContext).appendLog("无障碍服务已连接（屏幕文字采集）")
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent) {
        if (event.packageName?.toString() != PACKAGE) return
        eventCount++
        // 事件负载里的文字与事件源根节点必须在回调当下抓取，延迟后可能失效
        val texts = event.text
        if (texts != null && texts.isNotEmpty()) {
            for (t in texts) {
                val s = t?.toString()?.trim() ?: continue
                if (s.length in 3..1000) {
                    eventTexts.add(s)
                    while (eventTexts.size > 200) eventTexts.remove(eventTexts.iterator().next())
                }
            }
        }
        synchronized(this) {
            val old = eventRoot
            eventRoot = rootOfEvent(event)
            old?.recycle()
        }
        pending?.let { handler.removeCallbacks(it) }
        val task = Runnable { collectVisibleText(0) }
        pending = task
        handler.postDelayed(task, DEBOUNCE_MS)
    }

    override fun onInterrupt() {}

    override fun onDestroy() {
        connected = false
        pending?.let { handler.removeCallbacks(it) }
        synchronized(this) {
            eventRoot?.recycle()
            eventRoot = null
        }
        super.onDestroy()
    }

    /** 从事件源向上回溯到窗口根节点（Google 无障碍示例推荐的 rootInActiveWindow 为空时的兜底）。 */
    private fun rootOfEvent(event: AccessibilityEvent): AccessibilityNodeInfo? {
        var node: AccessibilityNodeInfo = event.source ?: return null
        var depth = 0
        while (depth++ < 64) {
            val parent = node.parent ?: return node
            node.recycle()
            node = parent
        }
        node.recycle()
        return null
    }

    private fun collectVisibleText(retry: Int) {
        var root = rootInActiveWindow
        val activePkg = root?.packageName?.toString()
        if (activePkg != null && activePkg != PACKAGE) {
            root?.recycle()
            root = null
        }
        var rootFrom = if (root != null) "active" else ""
        var windowCount = -1
        if (root == null && retry == 0) {
            synchronized(this) {
                root = eventRoot
                eventRoot = null
            }
            val pkg = root?.packageName?.toString()
            if (pkg != null && pkg != PACKAGE) {
                root?.recycle()
                root = null
            }
            if (root != null) rootFrom = "event"
        }
        if (root == null && retry == 0) {
            val res = weComWindowRoot()
            windowCount = res.second
            root = res.first
            if (root != null) rootFrom = "window"
        }
        if (root == null) {
            if (retry < 2) {
                val task = Runnable { collectVisibleText(retry + 1) }
                pending = task
                handler.postDelayed(task, 200L)
            } else {
                diag("root=null 窗口=$windowCount 事件源=${if (eventTexts.isNotEmpty()) "有文字" else "无"}")
                // 节点树彻底取不到时，仍把事件负载自带的文字走同一套过滤与入库流程
                val texts = ArrayList(eventTexts)
                eventTexts.clear()
                if (texts.isNotEmpty()) emitTexts(texts, "", "事件文字")
            }
            return
        }
        val texts = ArrayList<String>(eventTexts)
        dfs(root, texts, 0)
        root.recycle()
        eventTexts.clear()
        if (texts.isEmpty()) {
            diag("root=$rootFrom 可见文字=0")
            return
        }
        val sourceHint = texts.firstOrNull { it.length in 2..30 && !it.contains("。") } ?: ""
        emitTexts(texts, sourceHint, "root=$rootFrom 可见文字=${texts.size}")
    }

    /** 统一过滤、去重、计算时间并入队采集。 */
    private fun emitTexts(texts: List<String>, sourceHint: String, diagExtra: String) {
        val captureTime = TimeUtil.now()
        val store = LocalStore(applicationContext)
        val notifyTimes = store.notifyTimeMap()
        val notifySenders = store.notifySenderMap()
        val batch = ArrayList<CaptureItem>()
        for (t in texts) {
            if (t.length !in 3..1000) continue
            if (t in UI_NOISE) continue
            if (t.matches(UI_CONTROL_DESC) || t.matches(GROUP_TITLE)) continue
            if (t.startsWith("发消息或按住")) continue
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
            val key = store.contentKey(t)
            val notifyTime = notifyTimes[key] ?: ""
            val sender = notifySenders[key] ?: ""
            val time = CaptureItem.resolveTime(captureTime, notifyTime)
            batch.add(CaptureItem(
                channel = "accessibility",
                text = t,
                sourceHint = sourceHint,
                senderHint = sender,
                time = time,
                captureTime = captureTime,
                notifyTime = notifyTime
            ))
        }
        if (batch.isNotEmpty()) {
            CapturePipeline.enqueue(applicationContext, batch)
        }
        diag("$diagExtra 新增=${batch.size}")
    }

    /** getRootInActiveWindow() 为空时，从交互窗口列表中优先取企业微信窗口根节点。 */
    private fun weComWindowRoot(): Pair<AccessibilityNodeInfo?, Int> {
        val windows = getWindows()
        var fallback: AccessibilityNodeInfo? = null
        for (w in windows) {
            if (w.type != AccessibilityWindowInfo.TYPE_APPLICATION) continue
            val r = w.root ?: continue
            if (r.packageName?.toString() == PACKAGE) {
                fallback?.recycle()
                return r to windows.size
            }
            if (fallback == null && r.packageName == null) fallback = r else r.recycle()
        }
        return fallback to windows.size
    }

    /** 节流写入运行日志，便于在「查看日志」中确认事件是否到达与文字是否被过滤。 */
    private fun diag(extra: String) {
        val now = System.currentTimeMillis()
        if (now - lastDiagMs < 5000L && !extra.startsWith("root=null")) return
        lastDiagMs = now
        try {
            LocalStore(applicationContext).appendLog("[a11y] 事件=$eventCount $extra")
        } catch (_: Exception) { }
    }

    /** 只取节点真实 text：contentDescription 多为「更多，按钮」等控件描述，不是聊天正文。 */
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
