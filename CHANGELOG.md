# 更新与问题解决记录 / Changelog

本文件记录开源版各次提交**实际解决的问题与根因**，不含任何个人身份、密钥、证书或本机路径信息。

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
