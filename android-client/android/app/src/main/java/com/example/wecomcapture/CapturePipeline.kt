package com.example.wecomcapture

import android.content.Context
import kotlin.math.max

/**
 * 采集入口：本地计算标记 → 写手机本地 → 优先尝试群晖 mTLS 同步（方案 a），
 * 不可达时按攒批条件在本机调用 DeepSeek 整理（方案 b）。
 */
object CapturePipeline {
    private var lastSyncMs = 0L

    fun enqueue(ctx: Context, items: List<CaptureItem>) {
        if (items.isEmpty()) return
        val app = ctx.applicationContext
        val store = LocalStore(app)
        // 通知时间优先；若此前已按采集时间存下同一条消息，则回填真实通知时间并重算标记
        for (it in items) {
            if (it.notifyTime.isNotBlank()) {
                store.rememberNotifyTime(it.text, it.notifyTime)
                store.applyNotifyTime(it.text, it.notifyTime)
            }
            if (it.senderHint.isNotBlank()) {
                store.rememberNotifySender(it.text, it.senderHint)
                store.applyNotifySender(it.text, it.senderHint)
            }
        }
        // 本地对每条原始聊天记录计算标记（不依赖网络）
        val marked = items.map { it.copy(mark = it.localMark) }
        val added = store.addCaptured(marked)
        if (added == 0) return

        if (AppPrefs.serverEnabled(app)) {
            val now = System.currentTimeMillis()
            val interval = max(1, AppPrefs.syncIntervalMin(app)) * 60_000L
            if (now - lastSyncMs >= interval) {
                lastSyncMs = now
                SyncCoordinator.syncAsync(app)
            }
        } else if (AppPrefs.autoTriage(app)) {
            val pending = store.pendingCount()
            val sinceLast = System.currentTimeMillis() - AppPrefs.lastTriageMs(app)
            if (pending >= AppPrefs.minPending(app) &&
                sinceLast >= AppPrefs.minIntervalMin(app) * 60_000L) {
                DeepSeekClient.triageAsync(app)
            }
        }
    }
}
