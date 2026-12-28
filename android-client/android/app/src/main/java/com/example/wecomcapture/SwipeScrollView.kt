package com.example.wecomcapture

import android.content.Context
import android.util.AttributeSet
import android.view.MotionEvent
import android.view.ViewConfiguration
import android.widget.ScrollView
import kotlin.math.abs

/**
 * 首页滚动容器：无论手势起手落在可点击的待办卡片上，还是页面空白处，
 * 都能识别水平滑动并回调方向，用于三页循环切换；
 * 垂直滚动、单击勾选与长按菜单均不受影响。
 */
class SwipeScrollView @JvmOverloads constructor(
    context: Context, attrs: AttributeSet? = null
) : ScrollView(context, attrs) {

    /** 回调参数 dx：负值表示左滑，正值表示右滑。 */
    var horizontalSwipeListener: ((Float) -> Unit)? = null

    private val touchSlop = ViewConfiguration.get(context).scaledTouchSlop
    private val flingThreshold = 56f * context.resources.displayMetrics.density
    private var downX = 0f
    private var downY = 0f
    private var tracking = false
    private var horizontal = false

    private fun isHorizontalMove(ev: MotionEvent): Boolean {
        val dx = ev.x - downX
        val dy = ev.y - downY
        return abs(dx) > touchSlop && abs(dx) > abs(dy) * 1.4f
    }

    private fun finishGesture(ev: MotionEvent): Boolean {
        val dx = ev.x - downX
        val dy = ev.y - downY
        val fire = horizontal && ev.actionMasked == MotionEvent.ACTION_UP &&
            abs(dx) >= flingThreshold && abs(dx) > abs(dy) * 1.4f
        tracking = false
        horizontal = false
        if (fire) {
            horizontalSwipeListener?.invoke(dx)
            return true
        }
        return false
    }

    override fun onInterceptTouchEvent(ev: MotionEvent): Boolean {
        when (ev.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                downX = ev.x
                downY = ev.y
                tracking = true
                horizontal = false
            }
            MotionEvent.ACTION_MOVE -> {
                // 仅当子 View（卡片/CheckBox/按钮）已消费 DOWN 时才会走到这里
                if (tracking && !horizontal && isHorizontalMove(ev)) {
                    horizontal = true
                    return true // 拦截后子 View 收到 ACTION_CANCEL，不会误触点击或长按
                }
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                tracking = false
                horizontal = false
            }
        }
        return super.onInterceptTouchEvent(ev)
    }

    override fun onTouchEvent(ev: MotionEvent): Boolean {
        when (ev.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                // 空白处：DOWN 未被子 View 消费，会直接到达这里
                downX = ev.x
                downY = ev.y
                tracking = true
                horizontal = false
            }
            MotionEvent.ACTION_MOVE -> {
                if (tracking && !horizontal && isHorizontalMove(ev)) {
                    horizontal = true
                }
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                if (finishGesture(ev)) return true
            }
        }
        // 已判定为水平滑动时由本容器消费，避免 ScrollView 误滚动
        if (horizontal) return true
        return super.onTouchEvent(ev)
    }
}
