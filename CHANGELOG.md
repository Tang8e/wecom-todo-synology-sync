# 更新与问题解决记录 / Changelog

本文件记录开源版各次提交**实际解决的问题与根因**，不含任何个人身份、密钥、证书或本机路径信息。

---

## v0.2.25（versionCode 27）· 2026-12-30

### 解决的问题 / Fixed

**1. 多端待办勾选/编辑状态在同步时互相回退、两端数量对不上**
- **症状**：电脑端与手机端分别勾选或编辑同一条待办后再次同步，旧状态可能覆盖新状态；服务端账本重建或基准日调整后，本地旧待办仍显示，造成两端数量不一致。
- **根因**：状态同步仅依赖 `updated_at` / `ts` 与本地 `pending` 残留判断，缺少统一且严格递增的「最后状态变动时间」；同步第一步也没有把本机全部待办内容与状态上传给服务端做时间合并。
- **修复**：
  - 三端 `TodoItem` 新增 `state_changed_at`（epoch 秒，本地变动时严格递增），随 `/api/todos/update` 上报；
  - 新增同步第一步 `POST /api/todos/sync`（兼容旧接口 `/api/todos/restore`）：客户端上传本机基准日后的全部待办内容与状态，服务端 `done_overrides` 增列并按 `state_changed_at` 合并账本，返回新增/更新数；客户端拉取分发时也按同一时间仲裁，不晚于本地的服务端覆盖不再回退本地状态；
  - 手机端界面仅展示基准日及之后的待办（`visibleTodos()`，无日期条目保留）；非首次修改基准日时清理本地早于基准日的旧待办并重置同步游标，与电脑端 `within_base_date` 一致。
- **影响文件**：`CaptureItem.kt`、`LocalStore.kt`、`SyncClient.kt`、`SyncCoordinator.kt`、`MainActivity.kt`、`client.py`、`sync_client.py`、`pc_db.py`、`todo_state.py`、`server.py`、`store.py`、`db.py`、`merge.py`

**2. 开源副本补齐此前遗漏的诊断与界面资源**
- **修复**：同步 `AliveMonitor.kt`（后台存活心跳与断开诊断）、`tag_bg.xml`（完成时间标签）、`main_menu.xml`「查看日志」入口，以及通知方式与三连击勾选开关等代码，保持与手机端 `v0.2.25` 一致；同步时保留全部脱敏占位符。
- **影响文件**：`AliveMonitor.kt`、`tag_bg.xml`、`main_menu.xml`、`AppPrefs.kt`、`TodoNotifier.kt`、`WeComAccessibilityService.kt`、`WeComNotificationListener.kt`、`desktop_todo.py`、`auto_triage.py`、`base_date_picker.py`、`docs/USER_GUIDE_ZH.md`

---

## v0.2.23（versionCode 25）· 2026-12-29

### 解决的问题 / Fixed

**上下滚动待办列表时，顶部状态行与「待办 / 已完成 / 已删除」页签栏跟着一起滚动**
- **症状**：在事项列表上下滑动时，三列状态行（无障碍/通知/电池、待补传/待同步、群晖在线）和三页页签栏被滚出屏幕，需要滚回顶部才能切页或看状态。
- **根因**：`activity_main.xml` 把状态行与 `todoTabs` 放在 `SwipeScrollView` 内部的内容 LinearLayout 中，随滚动容器整体滚动。
- **修复**：将状态行与 `todoTabs`（含指示条）移出滚动容器，放入蓝色顶栏下方、滚动区上方的固定头部 `fixedTodoHeader`；`showTab()` 中该头部仅在首页显示，滚动内层顶部内边距由 14dp 收紧到 6dp。现在只有事项列表（及采集流水/设置内容）上下滚动，状态栏与页签栏始终冻结；切页动画、左右滑与勾选/长按均不受影响。
- **影响文件**：`activity_main.xml`、`MainActivity.kt`

---

## v0.2.22（versionCode 24）· 2026-12-29

### 解决的问题 / Fixed

**1. 待办卡片上左右滑无法切页、空白处与卡片表现不一致、连续快滑不能一直循环**
- **症状**：v0.2.18 只有空白处能滑；v0.2.20 尝试放宽后卡片上仍不触发；v0.2.21 卡片上可滑但空白处失效，且连续左滑几下后停止，无法从头循环。
- **根因**：
  - 手势监听原先挂在父容器 `setOnTouchListener` 上，而可点击的卡片/CheckBox 会先消费 DOWN/MOVE/UP，父容器收不到完整事件流；
  - 改用 `onInterceptTouchEvent` 拦截后，仅在「DOWN 被子 View 消费」时才会持续收到 MOVE，空白处 DOWN 未被消费则后续 MOVE 直接进入 `onTouchEvent`，拦截标志恒为 false；
  - 切页动画 260ms 期间 `tabSwitching=true`，动画未结束时的连续滑动被直接丢弃，导致无法持续循环。
- **修复**：
  - 新增 `SwipeScrollView.kt`（继承 `ScrollView`），在 `onInterceptTouchEvent`（卡片路径）与 `onTouchEvent`（空白路径）两条链路上统一判定水平滑动（位移 > `touchSlop` 且 > 垂直 ×1.4），判定后由容器消费，子 View 收到 `ACTION_CANCEL`，不误触勾选或长按菜单；抬手超过 56dp 回调滑动方向；
  - `activity_main.xml` 将 `scrollRoot` 换为 `com.example.wecomcapture.SwipeScrollView`；`MainActivity.kt` 移除原 `GestureDetector`/`setOnTouchListener`，改为接收水平滑动回调；
  - 新增 `pendingSwipeDelta` 队列：动画期间到达的滑动先保存方向，进场动画结束后立即执行下一页，实现 `待办 → 已完成 → 已删除 → 待办` 首尾相接无限循环；点击页签时清空队列。
- **影响文件**：`SwipeScrollView.kt`、`MainActivity.kt`、`activity_main.xml`

---

## v0.2.20（versionCode 22）· 2026-12-29

### 解决的问题 / Fixed

**1. 从「待办」切到「已完成」时明显卡顿**
- **症状**：待办页只有几条卡片时切页顺滑，切到有 26 条卡片的「已完成」页会顿一下；来回连续滑动观感不一致。
- **根因**：切页动画退场结束后在主线程同步执行完整 `refresh()`：重建全部卡片 View（约 130+ 个 View 与 drawable 解析）、写 SQLite「界面读库」日志并触发 1500 行全表排序清理、重复查询无障碍/通知/电池系统设置、刷新采集流水与同步状态，还打断了指示条平移动画。
- **修复**：
  - `refresh(forTabSwitch = true)`：切页只更新列表与页签，跳过系统权限 IPC、日志写入、同步状态与采集流水刷新，指示条动画不再被打断；
  - 新增 `todoPageCache` 三页卡片 View 缓存，切页只切换容器中的 View，不再每次重建；全量刷新（勾选/编辑/同步完成）时自动失效并按最新数据重建；
  - `LocalDb.appendLogLine` 的 1500 行上限清理由每次插入执行改为每 50 次插入执行一次，消除主线程数据库偶发尖峰。
  - 不升级数据库、不改动待办与同步数据。
- **影响文件**：`MainActivity.kt`、`LocalDb.kt`

**2. 关于页缺少开源协议、作者与社区/赞助入口**
- **修复**：「权限与设置 → 关于本应用」展示动态版本号、作者、GitHub 来源与 Apache-2.0 协议遵守说明，并新增「关注公众号」「赞赏支持」二维码弹窗（可长按识别/保存）。本仓库同步新增 `LICENSE`、`NOTICE`，README 与中文手册补充协议与赞赏说明。
- **影响文件**：`activity_main.xml`、`MainActivity.kt`、`README.md`、`docs/USER_GUIDE_ZH.md`、`LICENSE`、`NOTICE`、`docs/images/`、`res/drawable-nodpi/`

---

## v0.2.19（versionCode 21）· 2026-12-29

### 解决的问题 / Fixed

**1. 在待办卡片上左右滑会误触发勾选，观感像被删掉**
- **症状**：在事项卡片上左滑后事项从当前页消失，看起来像「滑动删除」，但项目里并没有侧滑删除功能。
- **根因**：手势判定用 `isOnTodoCard` 排除卡片区，卡片上的水平滑动穿透到「整行点击勾选」，勾选后淡出并从当前页移走。
- **修复**：移除卡片区排除，首页任意位置（含卡片上）都可左右滑动循环切页；`scrollRoot` 检测到水平位移超过 `touchSlop` 即消费后续触摸事件，杜绝误触勾选与长按菜单。删除入口仍只在长按子菜单里。
- **影响文件**：`MainActivity.kt`

**2. 勾选方式容易误触**
- **修复**：默认只点左侧方框勾选/取消；新增设置页「操作方式」与「连续三次点击卡片可勾选」开关（默认关闭，开启后 450ms 内三连击正文可勾选），`AppPrefs.tripleTapCheck` 持久化。
- **影响文件**：`AppPrefs.kt`、`MainActivity.kt`、`activity_main.xml`

**3. 版本号与余额显示位置**
- **修复**：首页日期行只显示日期，余额（DeepSeek Key 余额）移到日期行右侧、字号与日期一致，点击可手动刷新；设置页底部新增「关于本应用」栏，展示动态版本号、作者「躺师傅学会了摸爬滚打」、GitHub 项目地址，并新增「关注公众号」「赞赏支持」二维码弹窗入口。
- **影响文件**：`MainActivity.kt`、`activity_main.xml`、`res/drawable-nodpi/`

---

## v0.2.18（versionCode 20）· 2026-12-29

### 解决的问题 / Fixed

**1. 逐条通知模式刷新后顺序混乱**
- **根因**：Android 对不同通知 ID 主要按发布时间/排序键排列，逐条通知未设置 `setSortKey`/`setWhen`，刷新后时间接近导致乱序。
- **修复**：逐条通知按待办列表顺序生成 `setSortKey` 与 `setWhen`（完成时间优先、采集时间兜底），同步或勾选后同 ID 更新自动重排，不重复响铃。

**2. 首页冗余统计行与状态信息分散**
- **修复**：隐藏「待办 N · 已完成 N · 已删除 N · 待整理 N」统计行（页签已带数量）；顶部改为三列彩色状态行「无障碍 通知 电池｜待补传 N · 待同步 N｜群晖在线/离线」，绿色表示正常、红色表示异常，点击可直达权限设置或触发同步。

**3. 三页切换无手势与视觉引导**
- **修复**：三页（待办/已完成/已删除）支持首尾相接无限循环滑动，动画仅改 `translationX`/`alpha`（110ms 退场 + 150ms 进场），新增 2dp 蓝色页签指示条随翻页平移；页签点击走同一套动画。

**4. 界面观感与卡片交互打磨**
- **修复**：卡片整行可点并带勾选淡出、内边距与间距呼吸感、空态图标与引导文案、完成时间独立浅蓝小标签、设置页分组标题条；⋮ 菜单新增「查看日志」对话框入口。
- **影响文件**：`MainActivity.kt`、`TodoNotifier.kt`、`AppPrefs.kt`、`activity_main.xml`、`main_menu.xml`、`res/drawable/tag_bg.xml`

---

## v0.2.17（versionCode 19）· 2026-12-28

### 解决的问题 / Fixed

**排查 HyperOS 等机型后台被杀时点，缺少可观测日志**
- **修复**：新增 `AliveMonitor.kt`，每 2 分钟写一条 `[alive]` 心跳（pid、无障碍连接状态、通知绑定、电池豁免、亮/灭屏、距上次心跳分钟数），并记录主界面启动、无障碍服务连接/断开、通知监听绑定/断开、息屏/亮屏/解锁；「查看日志」置顶显示 `[a11y]`/`[alive]` 诊断行，`triage_log` 保留上限由 500 提到 1500 行。仅诊断，不改动采集逻辑、不启动前台服务。
- **影响文件**：`AliveMonitor.kt`、`MainActivity.kt`、`WeComAccessibilityService.kt`、`WeComNotificationListener.kt`、`LocalStore.kt`、`LocalDb.kt`

---

## v0.2.16（versionCode 18）· 2026-12-28

### 解决的问题 / Fixed

**首页保活状态与群晖在线不在同一行**
- **修复**：顶部状态行改为左右并列，左侧精简显示无障碍/通知/电池三项状态（可点击直达权限设置），右侧保留群晖连接状态（点击立即同步）；设置页详细权限状态行保持不变。
- **影响文件**：`MainActivity.kt`、`activity_main.xml`

---

## v0.2.15（versionCode 17）· 2026-12-28

### 解决的问题 / Fixed

**1. 自己发送的消息也会被无障碍采集进待办流水**
- **症状**：自己在企业微信聊天中发出的文字被屏幕文字采集并上传，可能整理成不属于自己的待办；自己发消息通常不产生系统通知，通知侧过滤覆盖不到。
- **根因**：`WeComAccessibilityService.dfs` 平铺采集所有可见 `node.text`，未区分消息气泡左右位置；通知拆出的发送人也未用于排除本人。
- **修复**：
  - `dfs` 读取 `boundsInScreen`，以聊天窗口（取不到时回退屏幕）为基准排除 x > 55%、y 在 8%～86% 的右侧消息气泡文本；同时排除宽度超过窗口 80% 的容器节点和顶部标题栏/底部输入区，遵循「宁可漏排自己，也不误排他人」；
  - 节点树可用时以可见节点为准，事件文字仅在节点树无文字时兜底，避免事件负载把自己消息重新带入；
  - `AppPrefs.selfNames()` 从 `identity.self_names` 或身份描述提取本人姓名，通知通道与发送人回填只在 `sender` 精确等于本人时排除；
  - 诊断新增「右气泡跳过=N」「跳过自己=N」，便于核验过滤是否生效。
- **影响文件**：`WeComAccessibilityService.kt`、`AppPrefs.kt`、`WeComNotificationListener.kt`

**2. 节点树取不到、只走事件文字兜底时无法排除自己消息**
- **症状**：部分机型 `rootInActiveWindow` 为 null，仅靠 `event.text` 兜底时没有坐标信息，自己发的消息仍会入库。
- **根因**：事件文字缓存只保存纯文本，没有记录来源节点的位置。
- **修复**：事件文字改为 `EventText(text, selfSide)`，在 `onAccessibilityEvent` 回调当下读取 `event.source.boundsInScreen` 标记是否靠右，兜底入库前剔除靠右的事件文字。
- **影响文件**：`WeComAccessibilityService.kt`

**3. 按姓名过滤会误伤别人提到自己的消息**
- **症状**：别人在群里说「某老师请个假」这类只是提到本人姓名的发言，会被按姓名前缀误过滤，导致真实待办漏采。
- **根因**：初版过滤直接匹配正文是否以「本人姓名：」开头，混淆了「发送人」与「正文内容」。
- **修复**：删除正文姓名前缀过滤，只在通知通道确认 `sender` 精确等于本人时排除；右侧气泡判据同样与正文是否包含本人姓名无关，他人发言正常采集。
- **影响文件**：`WeComAccessibilityService.kt`、`docs/USER_GUIDE_ZH.md`

---

## v0.2.14（versionCode 16）· 2026-12-28 · `f4cd182`

### 解决的问题 / Fixed

**1. 电脑端悬浮窗反复隐藏/展开后位置持续向下偏移**
- **症状**：点击右上角「-」收起浮窗为侧边「待办」小标签，再点「待办」展开，主窗口位置会向下移动；每重复一次继续下移。
- **根因**：`pc-client/todo/desktop_todo.py` 的 `_align_tab_to_root()` / `_align_root_to_tab()` 用 `winfo_rooty()`（窗口客户区屏幕坐标）计算出的值直接传给 `geometry("+x+y")`（窗口外框坐标）。两套坐标在 Windows 下相差一个固定的边框/标题栏高度，每次收起、展开都会累加一次偏移。
- **修复**：新增 `_win_pos`、`_tab_pos`、`_win_size`，全程以 `geometry` 坐标作为唯一位置来源；隐藏/展开只做纯算术对齐，拖动（含靠边吸附）同步更新记录值，不再读取 `winfo_rooty()` 回写几何。已通过 `py_compile` 语法校验。
- **影响文件**：`pc-client/todo/desktop_todo.py`

**2. 安卓端屏幕文字采集无法识别消息发送人**
- **症状**：通知通道已能拆出「发送人：正文」，但无障碍屏幕文字采集的 `senderHint` 一直为空；同一条消息经两条通道采集时 `mk1` 标记不一致，DeepSeek 整理时也看不到发送人。
- **根因**：`WeComAccessibilityService` 只平铺采集 `node.text`，未关联发送人；通知拆出的发送人仅随通知记录入库，没有回填给同内容的屏幕文字记录。
- **修复**：
  - `LocalStore` 新增 `rememberNotifySender` / `notifySenderMap` / `applyNotifySender`，按正文特征值 `contentKey` 记住并回填发送人，并重算 `mk1`；发送人复用现有 `notify_times` 表、以 `sender:` 前缀键共存，**不升级数据库、不清空本地待办**；
  - `CapturePipeline` 在通知入队时记住并回填发送人；
  - `WeComAccessibilityService.emitTexts` 按同内容回填 `senderHint`，参与 `mk1` 计算，使两通道 `sender` 与标记一致。
- **适用边界**：依赖企业微信开启「通知显示消息详情」且通知带「姓名：正文」；单聊或不带前缀时无法可靠判断，留空不猜测，避免误标发送人。
- **影响文件**：`LocalStore.kt`、`CapturePipeline.kt`、`WeComAccessibilityService.kt`、`docs/USER_GUIDE_ZH.md`、`README.md`

---

## v0.2.13（versionCode 15）· 2026-12-28 · `ce6cdbc`

### 解决的问题 / Fixed

**采集流水混入大量界面控件噪声**
- **症状**：采集流水中出现「更多，按钮」「智能助理，按钮」「返回，按钮」「发消息或按住…」「企业微信」、群名（含人数括号）、纯人名等界面文字，被当作聊天正文上传，污染原始记录并干扰 DeepSeek 判断。
- **根因**：上一版 `dfs` 为兜底读取了 `contentDescription`，而框架会自动合成「控件名，按钮」等描述；同时对群名、输入框提示未做过滤。
- **修复**：`dfs` 改为只取 `node.text`；`emitTexts` 增加合成控件描述正则、群名人数后缀正则、`发消息或按住…` 前缀过滤，并扩展 `UI_NOISE`。真实聊天消息（`node.text` 与 `event.text`）不受影响。
- **影响文件**：`WeComAccessibilityService.kt`、`docs/USER_GUIDE_ZH.md`

---

## v0.2.12（versionCode 14）· 2026-12-28（随 `ce6cdbc` 一并合入）

### 解决的问题 / Fixed

**无障碍开关已开、事件持续到达，但一条聊天记录都采不到**
- **症状**：系统无障碍设置显示已启用、回调事件数累积到数百次，但 `rootInActiveWindow` 与 `getWindows()` 均返回 `null`，无法读取任何节点文字。
- **根因**：部分机型/定制系统下主动拉取窗口节点树失败，原实现仅依赖延迟后的 `rootInActiveWindow`，没有使用事件自带的节点源与事件文字。
- **修复**：在 `onAccessibilityEvent` 回调当下用 `event.source` 向上回溯缓存窗口根节点，同时收集 `event.text` 作为节点树完全不可用时的兜底文字；根节点按 `active → event → window` 三级回退并重试，诊断日志写明来源与窗口数。
- **配套配置**：`accessibility_service_config.xml` 订阅 `typeAllMask`，补 `feedbackAllMask`、`flagReportViewIds`、`flagRequestEnhancedWebAccessibility`，`notificationTimeout` 降至 100ms。
- **影响文件**：`WeComAccessibilityService.kt`、`accessibility_service_config.xml`

---

## v0.2.11（versionCode 13）· 2026-12-28

### 解决的问题 / Fixed

**「查看日志」看不到无障碍诊断信息**
- **症状**：每次同步写入约 18 条「服务端覆盖」与长行「界面读库」，而日志只显示最后 4000 字符，`[a11y]` 诊断行被立即挤出窗口，无法判断事件是否到达。
- **修复**：`LocalStore.readLog()` 改为置顶显示最近 60 条 `[a11y]` /「无障碍服务」诊断行，再附最近 16 行普通日志；采集与同步逻辑不变。
- **影响文件**：`LocalStore.kt`

---

## v0.2.10（versionCode 12）· 2026-12-28

### 解决的问题 / Fixed

**无障碍「显示已开」但实际未连接，且新消息不触发采集**
- **症状**：系统设置里无障碍开关已打开，App 仍显示「未开/已开」无法区分服务是否真正绑定；聊天页收到新消息时无采集动作。
- **根因**：`accessibility_service_config.xml` 只订阅 `typeWindowStateChanged|typeViewTextChanged|typeViewScrolled`，漏掉 `typeWindowContentChanged`；`a11yOn()` 只查系统启用列表，无法识别小米/荣耀等机型的「受限设置」拦截。
- **修复**：事件订阅改为 `typeAllMask`；新增 `onServiceConnected` 与 `connected` 连接状态，界面区分「已开·运行中 / 已开·未连接」，权限弹窗增加「解除受限设置」引导；根节点为空时从交互窗口回退并重试；写入节流 `[a11y]` 诊断日志。
- **影响文件**：`accessibility_service_config.xml`、`WeComAccessibilityService.kt`、`MainActivity.kt`
