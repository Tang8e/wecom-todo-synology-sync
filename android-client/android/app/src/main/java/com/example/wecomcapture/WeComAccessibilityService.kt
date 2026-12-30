package com.example.wecomcapture

import android.accessibilityservice.AccessibilityService
import android.graphics.Rect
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
    /** 事件负载文字及来源节点是否靠右（本人消息气泡），避免在无节点树时误采自己发言。 */
    private data class EventText(val text: String, val selfSide: Boolean)
    private val eventTexts = LinkedHashSet<EventText>()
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
        /** 群名带人数后缀，如「示例交流群(14)」。 */
        private val GROUP_TITLE = Regex("^.+[（(]\\d+[)）]$")
        /** 聊天消息气泡靠右视为本人发送，跳过； limits 为相对窗口/屏幕的比例。 */
        private const val SELF_BUBBLE_X_RATIO = 0.55f
        private const val SELF_BUBBLE_TOP_RATIO = 0.08f
        private const val SELF_BUBBLE_BOTTOM_RATIO = 0.86f
    }

    override fun onServiceConnected() {
        super.onServiceConnected()
        connected = true
        AliveMonitor.noteEvent(applicationContext, "无障碍服务已连接（屏幕文字采集）")
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent) {
        if (event.packageName?.toString() != PACKAGE) return
        eventCount++
        // 事件源坐标与负载文字必须在回调当下抓取，延迟后可能失效
        val srcBounds = Rect()
        val src = event.source
        src?.getBoundsInScreen(srcBounds)
        src?.recycle()
        val selfSide = isSelfSideBounds(srcBounds, displayArea())
        val texts = event.text
        if (texts != null && texts.isNotEmpty()) {
            for (t in texts) {
                val s = t?.toString()?.trim() ?: continue
                if (s.length in 3..1000) {
                    eventTexts.add(EventText(s, selfSide))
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
        AliveMonitor.noteEvent(applicationContext, "无障碍服务已断开（可能被系统关闭或强停）")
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
                // 节点树彻底取不到时，事件文字按事件源坐标排除右侧自己消息后，走同一套过滤与入库
                val texts = ArrayList(eventTexts).filter { !it.selfSide }.map { it.text }
                eventTexts.clear()
                if (texts.isNotEmpty()) emitTexts(texts, "", "事件文字")
            }
            return
        }
        val area = screenArea(root)
        val texts = ArrayList<String>()
        val layoutSkipped = dfs(root, texts, 0, area)
        root.recycle()
        // 节点树可用时以可见节点为准（才能按气泡位置排除本人消息）；仅节点树无文字时才回退事件文字
        val fallback = if (texts.isEmpty()) ArrayList(eventTexts).filter { !it.selfSide }.map { it.text } else emptyList()
        eventTexts.clear()
        if (texts.isEmpty()) texts.addAll(fallback)
        if (texts.isEmpty()) {
            diag("root=$rootFrom 可见文字=0")
            return
        }
        val sourceHint = texts.firstOrNull { it.length in 2..30 && !it.contains("。") } ?: ""
        val skipInfo = if (layoutSkipped > 0) " 右气泡跳过=$layoutSkipped" else ""
        emitTexts(texts, sourceHint, "root=$rootFrom 可见文字=${texts.size}$skipInfo")
    }

    /** 统一过滤、去重、计算时间并入队采集。 */
    private fun emitTexts(texts: List<String>, sourceHint: String, diagExtra: String) {
        val captureTime = TimeUtil.now()
        val store = LocalStore(applicationContext)
        val notifyTimes = store.notifyTimeMap()
        val notifySenders = store.notifySenderMap()
        val selfNames = AppPrefs.selfNames(applicationContext)
        var selfSkipped = 0
        val batch = ArrayList<CaptureItem>()
        for (t in texts) {
            if (t.length !in 3..1000) continue
            // 不按正文是否包含/以本人姓名开头过滤：别人可能说「某老师请个假」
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
            if (sender.isNotBlank() && sender in selfNames) {
                selfSkipped++
                continue
            }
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
        diag("$diagExtra 新增=${batch.size}" + if (selfSkipped > 0) " 跳过自己=$selfSkipped" else "")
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

    /** 屏幕可用区域 [left, top, width, height]，事件回调当下取不到窗口根时使用。 */
    private fun displayArea(): IntArray {
        val dm = resources.displayMetrics
        return intArrayOf(0, 0, dm.widthPixels, dm.heightPixels)
    }

    /** 窗口/屏幕可用区域 [left, top, width, height]，用于判断消息气泡是否靠右。 */
    private fun screenArea(root: AccessibilityNodeInfo): IntArray {
        val rb = Rect()
        root.getBoundsInScreen(rb)
        if (!rb.isEmpty && rb.width() > 200 && rb.height() > 200) {
            return intArrayOf(rb.left, rb.top, rb.width(), rb.height())
        }
        return displayArea()
    }

    /** 企业微信聊天中自己发送的消息气泡靠右；排除容器、标题栏与输入区，宁漏排自己也不误排他人。 */
    private fun isSelfSideBounds(b: Rect, area: IntArray): Boolean {
        if (b.isEmpty) return false
        val w = area[2]
        val h = area[3]
        if (w <= 0 || h <= 0) return false
        // 聊天列表等宽容器不是气泡，避免把对方消息所在容器误判为本人消息
        if (b.width() > w * 0.8f) return false
        val rx = (b.left + b.width() / 2f - area[0]) / w
        val ry = (b.top + b.height() / 2f - area[1]) / h
        return rx > SELF_BUBBLE_X_RATIO && ry > SELF_BUBBLE_TOP_RATIO && ry < SELF_BUBBLE_BOTTOM_RATIO
    }

    private fun isSelfSide(node: AccessibilityNodeInfo, area: IntArray): Boolean {
        val b = Rect()
        node.getBoundsInScreen(b)
        return isSelfSideBounds(b, area)
    }

    /** 只取节点真实 text：contentDescription 多为「更多，按钮」等控件描述，不是聊天正文；返回右侧气泡跳过数。 */
    private fun dfs(node: AccessibilityNodeInfo?, out: MutableList<String>, depth: Int, area: IntArray): Int {
        if (node == null || depth > 24) return 0
        var skipped = 0
        val text = node.text?.toString()?.trim()
        if (!text.isNullOrEmpty() && node.isVisibleToUser) {
            if (isSelfSide(node, area)) skipped++ else out.add(text)
        }
        for (i in 0 until node.childCount) {
            skipped += dfs(node.getChild(i), out, depth + 1, area)
        }
        return skipped
    }
}
