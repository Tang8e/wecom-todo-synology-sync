package com.example.wecomcapture

import android.Manifest
import android.app.DatePickerDialog
import android.app.TimePickerDialog
import android.content.Intent
import android.graphics.Color
import android.graphics.Paint
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.provider.Settings
import android.text.SpannableStringBuilder
import android.text.Spanned
import android.text.style.ForegroundColorSpan
import android.view.GestureDetector
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.ViewConfiguration
import android.view.animation.AccelerateInterpolator
import android.view.animation.DecelerateInterpolator
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.ImageButton
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.appcompat.widget.PopupMenu
import androidx.core.app.NotificationManagerCompat
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Date
import java.util.Locale
import kotlin.math.abs

class MainActivity : AppCompatActivity() {

    private lateinit var tvTitle: TextView
    private lateinit var tvDate: TextView
    private lateinit var tvBalance: TextView
    private lateinit var tvAboutVersion: TextView
    private lateinit var btnFollowOfficial: Button
    private lateinit var btnSponsor: Button
    private var balanceText = ""
    private val balanceHandler = Handler(Looper.getMainLooper())
    /** 三页卡片视图缓存：切页只换 View，不重建 26 条卡片；全量刷新时失效。 */
    private val todoPageCache = arrayOfNulls<LinearLayout>(3)
    private lateinit var btnBack: ImageButton
    private lateinit var btnMenu: ImageButton
    private lateinit var fabTriage: ImageButton
    private lateinit var permCard: LinearLayout
    private lateinit var tvPermHint: TextView
    private lateinit var panelTodo: LinearLayout
    private lateinit var panelCapture: LinearLayout
    private lateinit var panelSettings: LinearLayout
    private lateinit var tvResult: TextView
    private lateinit var tvTodoStats: TextView
    private lateinit var tvServerMini: TextView
    private lateinit var tvKeepAliveMini: TextView
    private lateinit var tvSyncMini: TextView
    private lateinit var tabPending: TextView
    private lateinit var tabDone: TextView
    private lateinit var tabDeleted: TextView
    private lateinit var tabIndicatorRow: View
    private lateinit var tabIndicator: View
    private lateinit var tvCaptureStats: TextView
    private lateinit var tvPermStatus: TextView
    private lateinit var linearTodos: LinearLayout
    private lateinit var linearCaptured: LinearLayout
    private lateinit var etApiKey: EditText
    private lateinit var etBaseUrl: EditText
    private lateinit var etModel: EditText
    private lateinit var etIdentity: EditText
    private lateinit var etMinPending: EditText
    private lateinit var etMinInterval: EditText
    private lateinit var cbAutoTriage: CheckBox
    private lateinit var tvServerStatus: TextView
    private lateinit var etServerUrl: EditText
    private lateinit var etServerClientId: EditText
    private lateinit var etP12Password: EditText
    private lateinit var cbServerEnabled: CheckBox
    private lateinit var cbPerTodoNotify: CheckBox
    private lateinit var cbTripleTapCheck: CheckBox

    private lateinit var store: LocalStore
    private var currentTab = 0
    private var todoTab = 0   // 0=待办 1=已完成 2=已删除
    private lateinit var scrollRoot: View
    private lateinit var swipeDetector: GestureDetector
    private var tabSwitching = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        store = LocalStore(this)
        AliveMonitor.noteBoot(this, "主界面启动")

        tvTitle = findViewById(R.id.tvTitle)
        tvDate = findViewById(R.id.tvDate)
        tvBalance = findViewById(R.id.tvBalance)
        tvAboutVersion = findViewById(R.id.tvAboutVersion)
        btnFollowOfficial = findViewById(R.id.btnFollowOfficial)
        btnSponsor = findViewById(R.id.btnSponsor)
        btnFollowOfficial.setOnClickListener {
            showQrDialog("关注公众号", R.drawable.qr_wechat_official, "微信扫一扫，关注「躺师傅学会了摸爬滚打」\n长按图片可保存或识别")
        }
        btnSponsor.setOnClickListener {
            showQrDialog("赞赏支持", R.drawable.qr_donate, "如果本项目对你有帮助，可以自愿赞赏，感谢你的鼓励！\n长按图片可保存或识别")
        }
        btnBack = findViewById(R.id.btnBack)
        btnMenu = findViewById(R.id.btnMenu)
        fabTriage = findViewById(R.id.fabTriage)
        permCard = findViewById(R.id.permCard)
        tvPermHint = findViewById(R.id.tvPermHint)
        panelTodo = findViewById(R.id.panelTodo)
        panelCapture = findViewById(R.id.panelCapture)
        panelSettings = findViewById(R.id.panelSettings)
        tvResult = findViewById(R.id.tvResult)
        tvTodoStats = findViewById(R.id.tvTodoStats)
        tvServerMini = findViewById(R.id.tvServerMini)
        tvKeepAliveMini = findViewById(R.id.tvKeepAliveMini)
        tvSyncMini = findViewById(R.id.tvSyncMini)
        tabPending = findViewById(R.id.tabPending)
        tabDone = findViewById(R.id.tabDone)
        tabDeleted = findViewById(R.id.tabDeleted)
        tabIndicatorRow = findViewById(R.id.todoTabIndicatorRow)
        tabIndicator = findViewById(R.id.todoTabIndicator)
        tvCaptureStats = findViewById(R.id.tvCaptureStats)
        tvPermStatus = findViewById(R.id.tvPermStatus)
        linearTodos = findViewById(R.id.linearTodos)
        scrollRoot = findViewById(R.id.scrollRoot)
        linearCaptured = findViewById(R.id.linearCaptured)
        etApiKey = findViewById(R.id.etApiKey)
        etBaseUrl = findViewById(R.id.etBaseUrl)
        etModel = findViewById(R.id.etModel)
        etIdentity = findViewById(R.id.etIdentity)
        etMinPending = findViewById(R.id.etMinPending)
        etMinInterval = findViewById(R.id.etMinInterval)
        cbAutoTriage = findViewById(R.id.cbAutoTriage)
        tvServerStatus = findViewById(R.id.tvServerStatus)
        etServerUrl = findViewById(R.id.etServerUrl)
        etServerClientId = findViewById(R.id.etServerClientId)
        etP12Password = findViewById(R.id.etP12Password)
        cbServerEnabled = findViewById(R.id.cbServerEnabled)
        cbPerTodoNotify = findViewById(R.id.cbPerTodoNotify)
        cbPerTodoNotify.isChecked = AppPrefs.perTodoNotify(this)
        cbPerTodoNotify.setOnCheckedChangeListener { _, enabled ->
            AppPrefs.savePerTodoNotify(this, enabled)
            if (!enabled) TodoNotifier.clearNewAlert(this)
            TodoNotifier.refreshSummary(this, store.loadTodos())
        }
        cbTripleTapCheck = findViewById(R.id.cbTripleTapCheck)
        cbTripleTapCheck.isChecked = AppPrefs.tripleTapCheck(this)
        cbTripleTapCheck.setOnCheckedChangeListener { _, enabled ->
            AppPrefs.saveTripleTapCheck(this, enabled)
            refresh()
        }

        tvTitle.text = ""
        tvBalance.setOnClickListener { refreshBalance() }
        @Suppress("DEPRECATION")
        val pi = packageManager.getPackageInfo(packageName, 0)
        tvDate.text = SimpleDateFormat("M月d日 EEEE", Locale.CHINA).format(Date())
        tvAboutVersion.text = "版本：v${pi.versionName}"
        updateTitle()
        refreshBalance()
        SyncCoordinator.onSyncComplete = { if (!isFinishing && !isDestroyed) refresh() }
        balanceHandler.postDelayed(object : Runnable {
            override fun run() {
                if (!isFinishing && !isDestroyed) {
                    refreshBalance()
                    balanceHandler.postDelayed(this, 30 * 60_000L)
                }
            }
        }, 30 * 60_000L)

        // 不在界面回显 config.json 内置的 API Key；留空即沿用内置，填新值才覆盖
        etBaseUrl.setText(AppPrefs.baseUrl(this))
        etModel.setText(AppPrefs.model(this))
        etIdentity.setText(AppPrefs.identity(this))
        cbAutoTriage.isChecked = AppPrefs.autoTriage(this)
        etMinPending.setText(AppPrefs.minPending(this).toString())
        etMinInterval.setText(AppPrefs.minIntervalMin(this).toString())
        etServerUrl.setText(AppPrefs.serverBaseUrl(this))
        etServerClientId.setText(AppPrefs.clientId(this))
        cbServerEnabled.isChecked = AppPrefs.serverEnabled(this)

        tvServerMini.setOnClickListener { syncNow() }
        tvSyncMini.setOnClickListener { syncNow() }
        tvKeepAliveMini.setOnClickListener { showPermDialog() }

        // 待办三页切换：页签点击与页面任意位置左右滑动共用一个轻量动画切换
        tabPending.setOnClickListener { switchTodoTab(0) }
        tabDone.setOnClickListener { switchTodoTab(1) }
        tabDeleted.setOnClickListener { switchTodoTab(2) }
        val flingThreshold = 56f * resources.displayMetrics.density
        val touchSlop = ViewConfiguration.get(this).scaledTouchSlop
        var downX = 0f
        var downY = 0f
        var swallowingSwipe = false
        swipeDetector = GestureDetector(this, object : GestureDetector.SimpleOnGestureListener() {
            override fun onFling(e1: MotionEvent?, e2: MotionEvent, vx: Float, vy: Float): Boolean {
                if (currentTab != 0 || tabSwitching || e1 == null) return false
                val dx = e2.x - e1.x
                val dy = e2.y - e1.y
                if (abs(dx) < flingThreshold || abs(dx) <= abs(dy) * 1.4f) return false
                // 三页首尾相接：持续朝同一方向滑可 待办→已完成→已删除→待办 无限循环
                val delta = if (dx < 0) 1 else -1
                switchTodoTab((todoTab + delta + 3) % 3, delta)
                return true
            }
        })
        scrollRoot.setOnTouchListener { _, ev ->
            when (ev.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    downX = ev.x
                    downY = ev.y
                    swallowingSwipe = false
                }
                MotionEvent.ACTION_MOVE -> {
                    if (!swallowingSwipe) {
                        val dx = abs(ev.x - downX)
                        val dy = abs(ev.y - downY)
                        if (dx > touchSlop && dx > dy * 1.4f) swallowingSwipe = true
                    }
                }
            }
            swipeDetector.onTouchEvent(ev)
            // 水平滑动期间消费事件，避免下层卡片误触「整行点击勾选」或「长按删除菜单」
            swallowingSwipe
        }

        // 左上角返回箭头：从设置/采集流水回到「我的一天」
        btnBack.setOnClickListener { showTab(0) }

        // 系统返回键：先回到待办页，再按一次才退出 App
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (currentTab != 0) {
                    showTab(0)
                } else {
                    isEnabled = false
                    onBackPressedDispatcher.onBackPressed()
                }
            }
        })

        // 右上角菜单：设置与采集流水隐藏在此
        btnMenu.setOnClickListener { v ->
            val popup = PopupMenu(this, v)
            popup.menuInflater.inflate(R.menu.main_menu, popup.menu)
            popup.setOnMenuItemClickListener { item ->
                when (item.itemId) {
                    R.id.menu_home -> showTab(0)
                    R.id.menu_capture -> showTab(1)
                    R.id.menu_settings -> showTab(2)
                    R.id.menu_log -> {
                        val tv = TextView(this).apply {
                            text = store.readLog()
                            textSize = 11f
                            setTextColor(Color.parseColor("#37474F"))
                            setPadding(20, 12, 20, 12)
                        }
                        val scroll = android.widget.ScrollView(this).apply { addView(tv) }
                        AlertDialog.Builder(this)
                            .setTitle("整理与保活日志")
                            .setView(scroll)
                            .setPositiveButton("关闭", null)
                            .show()
                    }
                    R.id.menu_clear_done -> {
                        store.clearDoneTodos()
                        Toast.makeText(this, "已将已完成任务移到「已删除」，可随时恢复", Toast.LENGTH_SHORT).show()
                        SyncCoordinator.pushTodoChangesAsync(this)
                        refresh()
                    }
                    R.id.menu_sync -> syncNow()
                    R.id.menu_manual_add -> showManualAddDialog()
                    R.id.menu_base_date -> pickBaseDate()
                    R.id.menu_test -> addTestCapture()
                }
                true
            }
            popup.show()
        }

        // 右下角加号改为手动添加待办；同步已由点击群晖连接状态触发
        fabTriage.setOnClickListener { showManualAddDialog() }
        findViewById<Button>(R.id.btnSyncNow).setOnClickListener {
            saveSettings()
            syncNow()
        }
        findViewById<Button>(R.id.btnFixPerm).setOnClickListener { showPermDialog() }

        findViewById<Button>(R.id.btnGoA11y).setOnClickListener { openA11y() }
        findViewById<Button>(R.id.btnGoNotify).setOnClickListener { openNotify() }
        findViewById<Button>(R.id.btnGoBattery).setOnClickListener { openBattery() }
        findViewById<Button>(R.id.btnGoAppInfo).setOnClickListener { openAppInfo() }

        findViewById<Button>(R.id.btnSaveSettings).setOnClickListener {
            saveSettings()
            tvResult.text = "设置已保存；API Key 留空即沿用 config.json 内置值"
            Toast.makeText(this, "设置已保存", Toast.LENGTH_SHORT).show()
        }
        findViewById<Button>(R.id.btnResetKey).setOnClickListener {
            AppPrefs.clearApiKeyOverride(this)
            etApiKey.setText("")
            tvResult.text = "已恢复 config.json 内置 API Key"
            refresh()
        }
        findViewById<Button>(R.id.btnClearCaptured).setOnClickListener {
            store.clearCaptured()
            tvResult.text = "已清空采集流水"
            refresh()
        }
        findViewById<Button>(R.id.btnViewLog).setOnClickListener {
            tvResult.text = store.readLog()
        }

        showTab(0)
        refresh()
        // 无障碍服务可能在 Activity 之后才完成绑定，稍后刷新一次连接状态
        Handler(Looper.getMainLooper()).postDelayed({ if (!isFinishing && !isDestroyed) refresh() }, 1500L)

        // Android 13+ 通知栏常驻汇总与新待办提示需要运行时授权
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU && !TodoNotifier.hasPermission(this)) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 1009)
        }

        // 新设备或重装第一次运行：强制选择基准日并清空本机旧数据
        if (!AppPrefs.baseDateConfirmed(this)) {
            pickBaseDate(initial = true)
        } else if (!AppPrefs.hasP12Password(this)) {
            showP12PasswordDialog()
        } else {
            val uiPrefs = getSharedPreferences("ui", MODE_PRIVATE)
            if (missingPerms().isNotEmpty() && !uiPrefs.getBoolean("perm_dialog_shown", false)) {
                uiPrefs.edit().putBoolean("perm_dialog_shown", true).apply()
                Handler(Looper.getMainLooper()).postDelayed({ showPermDialog() }, 500)
            }
        }
    }

    /** 首次启动要求输入客户端证书口令（程序与配置均不内置）。 */
    private fun showP12PasswordDialog() {
        val input = EditText(this).apply {
            inputType = android.text.InputType.TYPE_CLASS_TEXT or
                android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD
            hint = "请输入 phone-client.p12 证书口令"
            setPadding(40, 20, 40, 20)
        }
        AlertDialog.Builder(this)
            .setTitle("设置客户端证书口令")
            .setMessage("本程序不内置证书口令，请输入生成证书时设置的 phone-client.p12 口令；仅保存在本机，可在「权限与设置」中修改。")
            .setView(input)
            .setCancelable(false)
            .setPositiveButton("保存") { _, _ ->
                val pwd = input.text.toString().trim()
                if (pwd.isNotBlank()) {
                    AppPrefs.saveServerSettings(
                        this, etServerUrl.text.toString(), etServerClientId.text.toString(),
                        pwd, cbServerEnabled.isChecked
                    )
                    etP12Password.setText(pwd)
                    SyncClient.clearSslCache()
                    refreshBalance()
                    SyncCoordinator.syncAsync(this)
                } else {
                    Toast.makeText(this, "口令不能为空，未设置将无法连接群晖", Toast.LENGTH_SHORT).show()
                    showP12PasswordDialog()
                }
            }
            .show()
    }

    /** 选择基准日：initial=true 时同时清空本机旧聊天记录、待办与账本。 */
    private fun pickBaseDate(initial: Boolean = false) {
        val cal = Calendar.getInstance()
        val dlg = DatePickerDialog(this, { _, y, m, d ->
            val value = String.format(Locale.US, "%04d-%02d-%02d", y, m + 1, d)
            AppPrefs.saveBaseDate(this, value)
            if (initial) {
                LocalStore(this).clearAll()
                AppPrefs.setSyncCursor(this, 0L)
                AppPrefs.setSyncTs(this, 0.0)
                TodoNotifier.refreshSummary(this, emptyList())
            }
            refresh()
            if (AppPrefs.serverEnabled(this)) SseClient.start(this)
            SyncCoordinator.syncAsync(this)
            Toast.makeText(this, "基准日已设为 $value", Toast.LENGTH_SHORT).show()
            if (!AppPrefs.hasP12Password(this)) showP12PasswordDialog()
        }, cal.get(Calendar.YEAR), cal.get(Calendar.MONTH), cal.get(Calendar.DAY_OF_MONTH))
        dlg.setTitle(if (initial) "首次运行：请选择待办基准日（之前内容不同步）" else "设置基准日")
        val minCal = Calendar.getInstance().apply { clear(); set(2026, Calendar.JANUARY, 1) }
        val maxCal = Calendar.getInstance().apply { clear(); set(2035, Calendar.DECEMBER, 31) }
        dlg.datePicker.minDate = minCal.timeInMillis
        dlg.datePicker.maxDate = maxCal.timeInMillis
        dlg.setCancelable(!initial)
        dlg.show()
    }

    override fun onResume() {
        super.onResume()
        refresh()
        if (!AppPrefs.baseDateConfirmed(this)) return
        if (AppPrefs.serverEnabled(this)) SseClient.start(this)
        // 只要打开 App 即视为已查看：先同步最新待办，再把已查看进度同步到服务端与电脑端
        if (currentTab == 0) SyncCoordinator.syncAsync(this) { markViewed() }
        else markViewed()
    }

    override fun onPause() {
        SseClient.stop()
        super.onPause()
    }

    /** 用户查看待办页：清除新待办瞬时提示，并把已查看进度同步给另一端。 */
    private fun markViewed() {
        TodoNotifier.clearNewAlert(this)
        val seq = AppPrefs.syncCursor(this)
        if (seq > 0L) {
            val ctx = applicationContext
            Thread {
                try { SyncClient.postSeen(ctx, seq) } catch (_: Exception) { }
            }.start()
        }
    }

    /** 待办/已完成/已删除三页轻量切换：只动画平移和透明度，不重建截图、不触发布局重排。 */
    private fun switchTodoTab(next: Int, dir: Int = 0) {
        if (next == todoTab) { refresh(); return }
        if (tabSwitching) return
        // 循环滑动时页号可能绕回，动画方向仍以手势方向为准
        val slideDir = if (dir != 0) dir else (if (next > todoTab) 1 else -1)
        tabSwitching = true
        // 指示条与内容同步滑动（仅平移一个 View）
        tabIndicatorRow.post { updateTabIndicator(true, next) }
        val shift = 36f * resources.displayMetrics.density
        linearTodos.animate().cancel()
        linearTodos.animate()
            .translationX(slideDir * shift)
            .alpha(0f)
            .setDuration(110L)
            .setInterpolator(AccelerateInterpolator())
            .withEndAction {
                if (isFinishing || isDestroyed) {
                    tabSwitching = false
                    return@withEndAction
                }
                todoTab = next
                linearTodos.translationX = -slideDir * shift
                refresh(forTabSwitch = true)
                linearTodos.animate()
                    .translationX(0f)
                    .alpha(1f)
                    .setDuration(150L)
                    .setInterpolator(DecelerateInterpolator())
                    .withEndAction { tabSwitching = false }
                    .start()
            }
            .start()
    }

    /** 页签指示条：仅平移一个 2dp View，随翻页/点击平滑移动。 */
    private fun updateTabIndicator(animated: Boolean, index: Int = todoTab) {
        val rowW = tabIndicatorRow.width
        if (rowW <= 0) {
            if (tabIndicatorRow.isShown) tabIndicatorRow.post { updateTabIndicator(animated, index) }
            return
        }
        val target = index * (rowW / 3f)
        if (animated) {
            tabIndicator.animate().translationX(target).setDuration(160L)
                .setInterpolator(DecelerateInterpolator()).start()
        } else {
            tabIndicator.translationX = target
        }
    }

    private fun showTab(idx: Int) {
        currentTab = idx
        if (idx == 0) markViewed()
        btnBack.visibility = if (idx == 0) View.GONE else View.VISIBLE
        panelTodo.visibility = if (idx == 0) View.VISIBLE else View.GONE
        panelCapture.visibility = if (idx == 1) View.VISIBLE else View.GONE
        panelSettings.visibility = if (idx == 2) View.VISIBLE else View.GONE
        fabTriage.visibility = if (idx == 0) View.VISIBLE else View.GONE
        updateTitle()
    }

    /** 「关于本应用」里的公众号/赞赏二维码弹窗，支持长按识别或保存图片。 */
    private fun showQrDialog(title: String, resId: Int, tip: String) {
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            setPadding(24, 20, 24, 20)
        }
        box.addView(TextView(this).apply {
            text = title
            textSize = 16f
            setTextColor(Color.parseColor("#1F2933"))
            setTypeface(null, android.graphics.Typeface.BOLD)
            gravity = Gravity.CENTER
        })
        val qrWidth = (240f * resources.displayMetrics.density).toInt()
        box.addView(ImageView(this).apply {
            setImageResource(resId)
            adjustViewBounds = true
            scaleType = ImageView.ScaleType.FIT_CENTER
            layoutParams = LinearLayout.LayoutParams(qrWidth, LinearLayout.LayoutParams.WRAP_CONTENT)
                .apply { topMargin = 14; bottomMargin = 10 }
        })
        box.addView(TextView(this).apply {
            text = tip
            textSize = 12f
            setTextColor(Color.parseColor("#6B7A8A"))
            gravity = Gravity.CENTER
        })
        val scroll = android.widget.ScrollView(this).apply { addView(box) }
        AlertDialog.Builder(this)
            .setTitle(title)
            .setView(scroll)
            .setPositiveButton("关闭", null)
            .show()
    }

    private fun updateTitle() {
        val base = when (currentTab) {
            1 -> "采集流水"
            2 -> "权限与设置"
            else -> "我的一天"
        }
        tvTitle.text = base
        tvBalance.text = balanceText
    }

    /** 用本地 Key 直连 DeepSeek 查询余额并显示在日期行右侧；点击余额可手动刷新。 */
    private fun refreshBalance() {
        Thread {
            val (ok, raw, low) = try { BalanceClient.query(this) }
                                 catch (_: Exception) { Triple(false, "", false) }
            val text = if (ok) (if (low) "余额不足 $raw" else raw) else ""
            runOnUiThread {
                balanceText = text
                updateTitle()
            }
        }.start()
    }

    private fun syncNow() {
        saveSettings()
        tvResult.text = "正在连接群晖（mTLS）或本机整理…"
        Toast.makeText(this, "正在全量同步…", Toast.LENGTH_SHORT).show()
        SyncCoordinator.syncAsync(this, full = true) { msg ->
            tvResult.text = msg
            refresh()
            Toast.makeText(this, msg, Toast.LENGTH_LONG).show()
        }
    }

    private fun triageNow() {
        saveSettings()
        tvResult.text = "正在整理（在线群晖 / 离线本机）…"
        Toast.makeText(this, "正在整理…", Toast.LENGTH_SHORT).show()
        SyncCoordinator.triageOrSyncAsync(this) { msg ->
            tvResult.text = msg
            refresh()
            Toast.makeText(this, msg, Toast.LENGTH_LONG).show()
        }
    }

    private fun addTestCapture() {
        val item = CaptureItem(
            channel = "test",
            text = "手机端测试：请于明天上午9点前把测试材料交到教务处",
            sourceHint = "测试群",
            senderHint = "测试同事",
            time = TimeUtil.now()
        )
        val added = store.addCaptured(listOf(item))
        tvResult.text = if (added > 0) "已写入本地测试采集；点群晖连接状态即可同步验证" else "测试采集已存在（去重）"
        Toast.makeText(this, tvResult.text, Toast.LENGTH_SHORT).show()
        refresh()
    }

    /** 完成时间选择框：点击弹出系统日期+时间选择器，不手打；返回输入框与取值函数。 */
    private fun dueTimeField(initial: String = ""): Pair<EditText, () -> String> {
        val field = EditText(this).apply {
            hint = "点此选择完成时间（可选）"
            setText(TimeUtil.normalizeDueTime(initial))
            setTextColor(Color.parseColor("#1F2933"))
            setHintTextColor(Color.parseColor("#9AA7B4"))
            setPadding(36, 24, 36, 24)
            isFocusable = false
            isClickable = true
            inputType = android.text.InputType.TYPE_NULL
        }
        field.setOnClickListener {
            val cal = Calendar.getInstance()
            val picked = TimeUtil.parseDue(field.text.toString())
            if (picked != null) cal.timeInMillis = picked
            DatePickerDialog(this, { _, y, m, d ->
                TimePickerDialog(this, { _, h, min ->
                    field.setText(String.format(Locale.CHINA, "%04d-%02d-%02d %02d:%02d",
                        y, m + 1, d, h, min))
                }, cal.get(Calendar.HOUR_OF_DAY), cal.get(Calendar.MINUTE), true).show()
            }, cal.get(Calendar.YEAR), cal.get(Calendar.MONTH),
                cal.get(Calendar.DAY_OF_MONTH)).show()
        }
        return field to { TimeUtil.normalizeDueTime(field.text.toString()) }
    }

    private fun showManualAddDialog() {
        val input = EditText(this).apply {
            hint = "例如：周五前把体质补测名单交教务处"
            setTextColor(Color.parseColor("#1F2933"))
            setHintTextColor(Color.parseColor("#9AA7B4"))
            setPadding(36, 24, 36, 24)
            inputType = android.text.InputType.TYPE_CLASS_TEXT or
                android.text.InputType.TYPE_TEXT_FLAG_MULTI_LINE
            minLines = 2
            maxLines = 4
        }
        val (dueInput, getDue) = dueTimeField()
        val clearBtn = Button(this).apply {
            text = "清除完成时间"
            textSize = 12f
            setTextColor(Color.parseColor("#8A97A5"))
            background = null
            setOnClickListener { dueInput.setText("") }
        }
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(20, 8, 20, 0)
            addView(input)
            addView(dueInput)
            addView(clearBtn)
        }
        AlertDialog.Builder(this)
            .setTitle("手动添加待办")
            .setView(box)
            .setPositiveButton("添加") { _, _ ->
                val text = MarkUtil.cleanContent(input.text.toString()).trim().take(120)
                if (text.isEmpty()) {
                    Toast.makeText(this, "待办内容不能为空", Toast.LENGTH_SHORT).show()
                    return@setPositiveButton
                }
                val now = TimeUtil.now()
                val mark = MarkUtil.makeManualMark(AppPrefs.clientId(this), text, now)
                val todo = TodoItem(
                    id = mark, text = text, source = "手动添加", time = now,
                    date = now.substring(0, 10), done = false, mark = mark,
                    sourceMsgId = "", origin = "manual",
                    dueTime = getDue().ifBlank { now.substring(0, 16) },
                    updatedAt = now
                )
                val added = store.mergeTodos(listOf(todo))
                store.addManualPending(todo)
                todoTab = 0
                tvResult.text = if (added > 0) "已添加待办，正在同步…" else "相同标记的待办已存在，未重复合并"
                Toast.makeText(this, tvResult.text, Toast.LENGTH_SHORT).show()
                refresh()
                SyncCoordinator.syncAsync(this) { msg ->
                    tvResult.text = msg
                    refresh()
                    Toast.makeText(this, msg, Toast.LENGTH_LONG).show()
                }
            }
            .setNegativeButton("取消", null)
            .show()
    }

    private fun addToCalendar(t: TodoItem) {
        if (!CalendarSync.hasPermission(this)) {
            requestPermissions(
                arrayOf(Manifest.permission.READ_CALENDAR, Manifest.permission.WRITE_CALENDAR),
                1010
            )
        } else {
            val (_, tip) = CalendarSync.addTodo(this, t)
            Toast.makeText(this, tip, Toast.LENGTH_SHORT).show()
        }
    }

    private fun showEditDialog(t: TodoItem) {
        val input = EditText(this).apply {
            setText(t.text)
            setTextColor(Color.parseColor("#1F2933"))
            setPadding(36, 24, 36, 24)
            inputType = android.text.InputType.TYPE_CLASS_TEXT or
                android.text.InputType.TYPE_TEXT_FLAG_MULTI_LINE
            minLines = 2
            maxLines = 4
        }
        val (dueInput, getDue) = dueTimeField(t.dueTime)
        val clearBtn = Button(this).apply {
            text = "清除完成时间"
            textSize = 12f
            setTextColor(Color.parseColor("#8A97A5"))
            background = null
            setOnClickListener { dueInput.setText("") }
        }
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(20, 8, 20, 0)
            addView(input)
            addView(dueInput)
            addView(clearBtn)
        }
        AlertDialog.Builder(this)
            .setTitle("编辑待办")
            .setView(box)
            .setPositiveButton("保存") { _, _ ->
                val text = MarkUtil.cleanContent(input.text.toString()).trim().take(120)
                if (text.isEmpty()) {
                    Toast.makeText(this, "待办内容不能为空", Toast.LENGTH_SHORT).show()
                    return@setPositiveButton
                }
                val due = getDue()
                store.updateTodo(t.id, text, due)
                refresh()
                SyncCoordinator.pushTodoChangesAsync(this) { msg ->
                    tvResult.text = msg
                    refresh()
                    Toast.makeText(this, msg, Toast.LENGTH_SHORT).show()
                }
            }
            .setNegativeButton("取消", null)
            .show()
    }

    private fun saveSettings() {
        val pending = etMinPending.text.toString().trim().toIntOrNull() ?: AppPrefs.minPending(this)
        val interval = etMinInterval.text.toString().trim().toIntOrNull() ?: AppPrefs.minIntervalMin(this)
        AppPrefs.saveApiKeyOverride(this, etApiKey.text.toString())
        AppPrefs.save(
            ctx = this,
            baseUrl = etBaseUrl.text.toString(),
            model = etModel.text.toString(),
            identity = etIdentity.text.toString(),
            autoTriage = cbAutoTriage.isChecked,
            minPending = pending,
            minIntervalMin = interval
        )
        AppPrefs.saveServerSettings(
            ctx = this,
            url = etServerUrl.text.toString(),
            clientId = etServerClientId.text.toString(),
            // 口令框不回显已保存口令；留空表示沿用本机已存口令，只有显式填写新口令才覆盖
            p12Password = etP12Password.text.toString().ifBlank { AppPrefs.p12Password(this) },
            enabled = cbServerEnabled.isChecked
        )
        SyncClient.clearSslCache()
        refreshBalance()
    }

    private fun a11yOn(): Boolean = try {
        val s = Settings.Secure.getString(contentResolver, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES) ?: ""
        s.contains(packageName)
    } catch (_: Exception) {
        false
    }

    private fun notifyOn(): Boolean =
        NotificationManagerCompat.getEnabledListenerPackages(this).contains(packageName)

    private fun batteryIgnored(): Boolean = try {
        val pm = getSystemService(POWER_SERVICE) as PowerManager
        pm.isIgnoringBatteryOptimizations(packageName)
    } catch (_: Exception) {
        true
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == 1010) {
            val ok = CalendarSync.hasPermission(this)
            Toast.makeText(this, if (ok) "日历权限已开启，长按待办选「日历」即可添加" else "未授予日历权限", Toast.LENGTH_SHORT).show()
            refresh()
        }
    }

    private fun missingPerms(): List<Pair<String, () -> Unit>> {
        val out = mutableListOf<Pair<String, () -> Unit>>()
        if (!a11yOn()) out += "无障碍服务（屏幕文字采集）" to { openA11y() }
        if (!notifyOn()) out += "通知使用权（通知采集，真实通知时间）" to { openNotify() }
        if (!batteryIgnored()) out += "忽略电池优化（后台保活）" to { openBattery() }
        return out
    }

    private fun jump(action: String, tip: String) {
        try {
            startActivity(Intent(action))
            Toast.makeText(this, tip, Toast.LENGTH_LONG).show()
        } catch (_: Exception) {
            Toast.makeText(this, "此机型不支持直接跳转，请到系统设置手动查找", Toast.LENGTH_LONG).show()
        }
    }

    private fun openA11y() = jump(
        Settings.ACTION_ACCESSIBILITY_SETTINGS,
        "请打开「企微屏幕文字采集」；灰色受限请先点「应用详情」解除"
    )

    private fun openNotify() = jump(
        Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS,
        "请勾选「企微通知采集」"
    )

    private fun openBattery() = jump(
        Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS,
        "请将「企微待办·手机端」设为不优化"
    )

    private fun openAppInfo() {
        try {
            startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:$packageName")))
            Toast.makeText(this, "小米：先关纯净模式并重启，再找「允许受限设置」", Toast.LENGTH_LONG).show()
        } catch (_: Exception) {
            Toast.makeText(this, "无法打开应用详情，请到系统设置 → 应用管理查找", Toast.LENGTH_LONG).show()
        }
    }

    private fun showPermDialog() {
        val missing = missingPerms().toMutableList()
        if (a11yOn() && !WeComAccessibilityService.connected) {
            missing += "无障碍服务未连接（解除受限设置）" to { openAppInfo() }
        }
        if (missing.isEmpty()) {
            Toast.makeText(this, "权限已全部开启", Toast.LENGTH_SHORT).show()
            return
        }
        val labels = missing.map { it.first }.toTypedArray() + "打开应用详情（小米解除受限设置）"
        AlertDialog.Builder(this)
            .setTitle("开启自动采集所需权限")
            .setMessage("点任意一项直达对应系统设置页。\n小米若显示「由受限设置控制」：先关纯净模式并重启，再在应用详情允许受限设置；或双击电脑上的「手机权限一键开启.bat」一次配齐。")
            .setItems(labels) { _, which ->
                if (which < missing.size) missing[which].second.invoke() else openAppInfo()
            }
            .setNegativeButton("稍后再说", null)
            .show()
    }

    private fun cardParams(): LinearLayout.LayoutParams =
        LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
            .apply { bottomMargin = 8 }

    /** forTabSwitch=true 时只更新列表与页签，跳过权限 IPC、SQLite 日志与同步状态刷新，保证切页满帧。 */
    private fun refresh(forTabSwitch: Boolean = false) {
        val okColor = Color.parseColor("#2E7D32")
        val badColor = Color.parseColor("#C0392B")
        val active = Color.parseColor("#1E7FB8")
        val inactive = Color.parseColor("#8A97A5")
        if (!forTabSwitch) {
            val missing = missingPerms()
            if (missing.isEmpty()) {
                permCard.visibility = View.GONE
            } else {
                permCard.visibility = View.VISIBLE
                tvPermHint.text = "待开启：" + missing.joinToString("、") { it.first }
            }
            val a11yOn = a11yOn()
            val notifyOk = notifyOn()
            val batteryOk = batteryIgnored()
            val a11yText = if (!a11yOn) "未开" else if (WeComAccessibilityService.connected) "已开·运行中" else "已开·未连接"
            tvPermStatus.text = "无障碍 $a11yText ｜ 通知使用权 ${if (notifyOk) "已开" else "未开"} ｜ 电池白名单 ${if (batteryOk) "已开" else "未开"}"
            // 首页第一行三列：无障碍 通知 电池（逐项着色）｜待补传/待同步｜群晖在线，绿色=OK 红色=有问题
            val statusText = SpannableStringBuilder()
            fun appendStatus(label: String, ok: Boolean) {
                val start = statusText.length
                if (start > 0) statusText.append("  ")
                statusText.append(label)
                statusText.setSpan(ForegroundColorSpan(if (ok) okColor else badColor),
                    start, statusText.length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
            }
            appendStatus("无障碍", a11yOn && WeComAccessibilityService.connected)
            appendStatus("通知", notifyOk)
            appendStatus("电池", batteryOk)
            tvKeepAliveMini.text = statusText

            val pendingUpload = store.pendingUploadCount()
            val pendingChanges = store.pendingDoneChanges().length()
            tvSyncMini.text = "待补传$pendingUpload · 待同步$pendingChanges"
            tvSyncMini.setTextColor(if (pendingUpload == 0 && pendingChanges == 0) okColor else badColor)
            val lastStatus = AppPrefs.lastServerStatus(this)
            val online = AppPrefs.serverEnabled(this) && !lastStatus.startsWith("离线") &&
                !lastStatus.startsWith("未启用") && !lastStatus.startsWith("上传失败") &&
                !lastStatus.startsWith("拉取失败") && lastStatus != "未检测"
            tvServerMini.text = if (online) "群晖在线" else "群晖离线"
            tvServerMini.setTextColor(if (online) okColor else badColor)
            tvServerStatus.text = "群晖：${lastStatus} ｜ 地址：${AppPrefs.serverBaseUrl(this)}"
            updateTabIndicator(false)
            todoPageCache.fill(null)
        }

        val todos = store.loadTodos()
        if (!forTabSwitch) {
            store.appendLog("界面读库 ${todos.map { "${it.mark.take(12)}:done=${it.done},del=${it.deleted}" }}")
        }
        val (pending, done, deleted) = TodoItem.split(todos)
        tvTodoStats.visibility = View.GONE
        tabPending.text = "待办 (${pending.size})"
        tabDone.text = "已完成 (${done.size})"
        tabDeleted.text = "已删除 (${deleted.size})"
        tabPending.setTextColor(if (todoTab == 0) active else inactive)
        tabDone.setTextColor(if (todoTab == 1) active else inactive)
        tabDeleted.setTextColor(if (todoTab == 2) active else inactive)
        tabPending.setTypeface(null, if (todoTab == 0) android.graphics.Typeface.BOLD else android.graphics.Typeface.NORMAL)
        tabDone.setTypeface(null, if (todoTab == 1) android.graphics.Typeface.BOLD else android.graphics.Typeface.NORMAL)
        tabDeleted.setTypeface(null, if (todoTab == 2) android.graphics.Typeface.BOLD else android.graphics.Typeface.NORMAL)

        val visible = when (todoTab) {
            1 -> done
            2 -> deleted
            else -> pending
        }
        var page = todoPageCache[todoTab]
        if (page == null) {
            page = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
            }
            buildTodoCards(page, visible, todoTab, active)
            todoPageCache[todoTab] = page
        }
        if (linearTodos.childCount != 1 || linearTodos.getChildAt(0) !== page) {
            linearTodos.removeAllViews()
            linearTodos.addView(page)
        }
        if (!forTabSwitch) refreshCaptured()
    }

    /** 首次进入某页或数据变化时构建该页卡片；切页时直接复用缓存 View。 */
    private fun buildTodoCards(page: LinearLayout, visible: List<TodoItem>, tabIndex: Int, active: Int) {
        val isDeleted = tabIndex == 2
        val isDone = tabIndex == 1
        if (visible.isEmpty()) {
            val empty = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                gravity = Gravity.CENTER_HORIZONTAL
                setBackgroundResource(R.drawable.card_bg)
                setPadding(16, 28, 16, 28)
                layoutParams = cardParams()
            }
            empty.addView(TextView(this).apply {
                text = "＋"
                textSize = 30f
                setTextColor(Color.parseColor("#C5D4E0"))
            })
            empty.addView(TextView(this).apply {
                text = when (tabIndex) {
                    1 -> "还没有已完成的待办"
                    2 -> "还没有已删除的待办"
                    else -> "暂无待办 · 点右下角 ＋ 手动添加"
                }
                textSize = 13f
                setTextColor(Color.parseColor("#9AA7B4"))
                setPadding(0, 8, 0, 0)
            })
            page.addView(empty)
        }
        // 各页内部按「待完成时间降序、无则按采集时间降序」显示（TodoItem.split 已排序）
        for (t in visible) {
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setBackgroundResource(R.drawable.card_bg)
                setPadding(14, 11, 14, 11)
                layoutParams = cardParams()
            }
            if (!isDeleted) {
                val cb = CheckBox(this).apply {
                    isChecked = t.done
                    setPadding(0, 0, 8, 0)
                }
                cb.setOnCheckedChangeListener { _, checked ->
                    store.setTodoDone(t.id, checked)
                    if (checked) CalendarSync.removeTodo(this@MainActivity, t)
                    SyncCoordinator.pushDoneAsync(this@MainActivity, t.id, checked)
                    // 勾选/取消后先淡出再移动页签，过渡顺滑（只改 alpha，不重建截图）
                    row.isEnabled = false
                    cb.isEnabled = false
                    row.animate().alpha(0f).setDuration(120L)
                        .setInterpolator(AccelerateInterpolator())
                        .withEndAction {
                            if (!this@MainActivity.isFinishing && !this@MainActivity.isDestroyed) {
                                this@MainActivity.refresh()
                            }
                        }.start()
                }
                // 默认只点方框勾选；开启开关后快速连点卡片三次也可勾选
                if (AppPrefs.tripleTapCheck(this@MainActivity)) {
                    var tapCount = 0
                    var lastTapMs = 0L
                    row.setOnClickListener {
                        val now = System.currentTimeMillis()
                        tapCount = if (now - lastTapMs <= 450L) tapCount + 1 else 1
                        lastTapMs = now
                        if (tapCount >= 3) {
                            tapCount = 0
                            cb.isChecked = !cb.isChecked
                        }
                    }
                }
                row.addView(cb)
            }
            val textBox = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            }
            if (t.dueTime.isNotBlank()) {
                textBox.addView(TextView(this).apply {
                    text = t.dueTime
                    textSize = 10.5f
                    setTextColor(Color.parseColor(if (isDone || isDeleted) "#9AA7B4" else "#1E7FB8"))
                    setBackgroundResource(R.drawable.tag_bg)
                    setPadding(8, 2, 8, 2)
                })
            }
            val main = TextView(this).apply {
                text = t.text
                textSize = 15f
                setTextColor(if (isDone || isDeleted) Color.parseColor("#9AA7B4") else Color.parseColor("#1F2933"))
                if (isDone || isDeleted) paintFlags = paintFlags or Paint.STRIKE_THRU_TEXT_FLAG
            }
            val sub = TextView(this).apply {
                text = if (t.source.isBlank()) t.time else "${t.source} · ${t.time}"
                textSize = 11f
                setTextColor(Color.parseColor("#9AA7B4"))
                setPadding(0, 4, 0, 0)
            }
            textBox.addView(main)
            textBox.addView(sub)

            row.addView(textBox)
            if (isDeleted) {
                row.addView(TextView(this).apply {
                    text = "恢复"
                    textSize = 12f
                    setTextColor(active)
                    setPadding(10, 6, 4, 6)
                    setOnClickListener {
                        store.setTodoDeleted(t.id, false)
                        refresh()
                        SyncCoordinator.pushTodoChangesAsync(this@MainActivity)
                    }
                })
            }
            // 长按弹出菜单统一承载「编辑 / 日历 / 删除」，不再长按直接删除，避免误触
            row.setOnLongClickListener { anchor ->
                val popup = PopupMenu(this, anchor)
                if (isDeleted) {
                    popup.menu.add("恢复").setOnMenuItemClickListener {
                        store.setTodoDeleted(t.id, false)
                        refresh()
                        SyncCoordinator.pushTodoChangesAsync(this)
                        true
                    }
                } else {
                    popup.menu.add("编辑").setOnMenuItemClickListener {
                        showEditDialog(t)
                        true
                    }
                    if (!isDone) {
                        popup.menu.add("日历").setOnMenuItemClickListener {
                            addToCalendar(t)
                            true
                        }
                    }
                    popup.menu.add("删除").setOnMenuItemClickListener {
                        store.setTodoDeleted(t.id, true)
                        CalendarSync.removeTodo(this, t)
                        refresh()
                        SyncCoordinator.pushTodoChangesAsync(this)
                        Toast.makeText(this, "已移入「已删除」，可随时恢复", Toast.LENGTH_SHORT).show()
                        true
                    }
                }
                popup.show()
                true
            }
            page.addView(row)
        }
    }

    private fun refreshCaptured() {
        val captured = store.loadCaptured().reversed()
        tvCaptureStats.text = "本地采集 ${captured.size} 条（上限 ${LocalStore.MAX_CAPTURED} 条，日志不记正文）"
        linearCaptured.removeAllViews()
        for (c in captured.take(100)) {
            val card = TextView(this).apply {
                text = "[${c.channel}] ${c.time} ${c.source()}${if (c.triaged) " · 已整理" else " · 待整理"}\n${c.text}"
                textSize = 13f
                setTextColor(Color.parseColor("#1F2933"))
                setBackgroundResource(R.drawable.card_bg)
                setPadding(14, 12, 14, 12)
                layoutParams = cardParams()
            }
            linearCaptured.addView(card)
        }
    }
}
