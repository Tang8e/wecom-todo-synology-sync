# 企业微信待办 · 群晖协同版

[English](README_EN.md) ｜ 中文

[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Android](https://img.shields.io/badge/Android-8.0%2B-3DDC84?logo=android&logoColor=white)](https://developer.android.com/)
[![JDK](https://img.shields.io/badge/JDK-17-ED8B00?logo=openjdk&logoColor=white)](https://adoptium.net/)
[![Gradle](https://img.shields.io/badge/Gradle-8.7-02303A?logo=gradle&logoColor=white)](https://gradle.org/)
[![TLS](https://img.shields.io/badge/mTLS-TLS%201.2%2B-059669)](https://en.wikipedia.org/wiki/Mutual_authentication)
[![SQLite](https://img.shields.io/badge/SQLite-Relational-003B57?logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![DeepSeek](https://img.shields.io/badge/DeepSeek-deepseek--chat-4D6BFE)](https://api.deepseek.com/)

> 电脑端 / 手机端 / 群晖 Docker 三端协同的企业微信待办系统：只读采集本地聊天记录，DeepSeek 提炼待办，mTLS 双向证书加密同步，SSE 即时推送，三端全部使用 SQLite 关系化存储。

---

## ✨ 功能特性

- **待办 / 已完成 / 已删除** 三页，勾选与删除可逆、可恢复，按完成时间降序、采集时间兜底排序
- 可编辑正文与完成时间（日期时间选择器），完成时间独立成浅蓝小标签，正文只留事项
- 本地 `mk1` / `mc1` 标记，任意位置去除 `@所有人`，跨群近似正文按一条算
- 在线由群晖统一 DeepSeek 整理，离线本机整理并联网自动补传
- 在线/离线双账本，重连或重启服务不会重复调用 DeepSeek
- 首次运行选择基准日（年月日），基准日之前内容不同步
- SSE 即时同步、心跳保活、僵尸连接清理、每日自动备份、上限裁剪回收
- 新待办提示：电脑端闪烁 + 提示音 + 悬停清除；手机端常驻汇总或每条待办单独通知；任一端查看后两端同步清除
- 手机端长按弹出菜单（编辑 / 日历 / 删除），系统日历同步，本地 Key 查询余额
- 手机端三页左右滑动无限循环切换，状态行与页签固定不随列表滚动，轻量位移动画
- 手机端通知展示方式开关（汇总 / 逐条并排序）与勾选方式（点方框 / 可选三连击）
- 三端按最后状态变动时间（`state_changed_at`）仲裁状态、`/api/todos/sync` 全量合并；按基准日过滤展示与清理旧待办
- 排除自己发送的消息（右侧气泡 + 通知发送人）、发送人回填、`[a11y]` / `[alive]` 采集与保活诊断
- 三端全部关系化 SQLite（无 JSON 文本列），WAL + 跨进程锁
- 电脑端浮窗点 `-` 收起、点群晖状态同步（`✓` 提示）；收起/展开保持原位不累积下移；启动/停止脚本正常自动退出；无内置示例数据
- mTLS 1.2+ 双向证书、SAN 主机名校验、SHA-256 指纹白名单、速率限制

---

## 🖼️ 图示

### 系统架构

![系统架构](docs/images/zh/architecture.svg)

### 同步流程

![同步流程](docs/images/zh/dataflow.svg)

### 三端关系化表结构

![三端关系化表结构](docs/images/zh/schema.svg)

### 界面示意（示例数据，非真实待办）

![界面示意](docs/images/zh/ui-overview.svg)

### 📸 真实界面截图

**电脑端浮窗（三页待办 + 群晖在线）与收起后的「待办」小标签**

<table>
  <tr>
    <td width="62%" valign="middle"><img src="assets/pc-floating-main.png" alt="电脑端浮窗（三页待办 + 群晖在线）" width="100%"/></td>
    <td width="38%" valign="middle"><img src="assets/pc-floating-tab.png" alt="收起后的待办小标签" width="100%"/></td>
  </tr>
</table>

**电脑端采集与同步日志**

![PC Startup Log](docs/images/screenshots/pc-startup-log.png)

**手机端「我的一天」主页面**

![Android Home](assets/image-20261230-192404-534fc3d2.jpg)

---

## 🚀 快速开始

### 1. 生成双向证书

```bash
python server/tools/gen_certs.py --nas-ip <NAS_LAN_IP> --dns <YOUR_DOMAIN> --password "<STRONG_PASSWORD>" --force
```

Windows 用户可直接双击 `tools\一键生成证书.bat`。

### 2. 填写配置

在以下三处填入自己的 DeepSeek API Key 与群晖地址：

- `pc-client/config.json` → `api.api_key`, `server.base_url`
- `android-client/android/app/src/main/assets/config.json` → `deepseek.api_key`, `server.base_url`
- 服务端：环境变量 `DEEPSEEK_API_KEY`

### 3. 部署服务端

```bash
cd /volume1/docker/wecom-todo
docker compose up -d
```

群晖放行 **TCP 60443**。

### 4. 启动两端

- **电脑端**：双击 `pc-client\fetch_all.bat`（首次运行选择基准日；需先按 [`PLACE_TOOLS_HERE.md`](pc-client/collector/tools/PLACE_TOOLS_HERE.md) 放置上游采集脚本）。
- **手机端**：将 `android-client/android/` 复制到**纯英文路径**，执行 `gradle assembleDebug`，安装 APK 后首次运行输入 P12 证书口令。

---

## 🧩 环境要求

| 端 | 要求 |
|---|---|
| 服务端 | Synology Container Manager（DSM 7.x）/ Docker Compose v2，`python:3.12-slim`，TCP 60443 |
| 电脑端 | Windows 10/11 + Administrator，Python 3.12+，`pycryptodome>=3.19,<4`，`zstandard>=0.22,<1`，企业微信桌面端已登录 |
| 手机端 | Android 8.0+（minSdk 26 / targetSdk 34），JDK 17，Gradle 8.7，AGP 8.5.2，Kotlin 1.9.24，纯英文编译路径 |
| 公共 | DeepSeek API Key（`deepseek-chat`），TLS 1.2+，`openssl`（支持 `PBE-SHA1-3DES` + `sha1` MAC） |

完整版本表：[`OPENSOURCE.md`](OPENSOURCE.md) 第 5 节 · [`docs/USER_GUIDE_ZH.md`](docs/USER_GUIDE_ZH.md)「前置：环境与版本要求」

---

## 💛 关注与赞赏

欢迎关注作者微信公众号获取项目更新；若本项目对你有帮助，也欢迎自愿赞赏支持。

| 关注公众号 | 赞赏支持 |
|---|---|
| ![关注公众号](docs/images/qr_wechat_official.png) | ![赞赏支持](docs/images/qr_donate.png) |

> 作者：躺师傅学会了摸爬滚打 · 来源：[github.com/Tang8e/wecom-todo-synology-sync](https://github.com/Tang8e/wecom-todo-synology-sync)

---

## 📁 文档导航

- [更新与问题解决记录 / Changelog](CHANGELOG.md) — 已解决的问题、根因与修复
- [中文完整部署与验收手册](docs/USER_GUIDE_ZH.md) — 部署、API、同步规则与排障
- [开源说明 (EN/中文)](OPENSOURCE.md) — 脱敏细节、路径映射、上游工具移除与版本
- [上游采集工具 (EN/中文)](pc-client/collector/tools/PLACE_TOOLS_HERE.md) — 最小文件清单与兼容性配置
- [图示生成脚本](docs/generate_images.py) — 从项目真实配置与源码重新生成架构 / 流程 / 表结构 SVG
- [截图脱敏脚本](docs/process_screenshots.py) — 裁切与打码真实截图用于发布

---

## 📜 开源协议

本项目采用 **Apache License 2.0** 开源协议（见 [`LICENSE`](LICENSE) 与 [`NOTICE`](NOTICE)）：允许自由使用、修改、商用与私有部署，需保留版权声明、协议文本、`NOTICE` 及修改说明；协议包含明确的专利授权，不提供任何担保。本协议仅覆盖本仓库分发的自有代码，不覆盖未随仓库分发的上游采集/解密工具。

> 作者：躺师傅学会了摸爬滚打 · 手机端「权限与设置 → 关于本应用」同步说明本协议并附有仓库地址。

---

## 🔒 开源说明

本仓库为脱敏开源版：**不含**任何私钥、证书、API Key、企业微信密钥、解密聊天库、运行数据库、日志、APK、Docker 镜像或个人数据；README 中由作者主动提供的界面截图除外，可能包含真实界面文字。上游采集脚本未声明开源许可证，**未随仓库分发**，请按 [`PLACE_TOOLS_HERE.md`](pc-client/collector/tools/PLACE_TOOLS_HERE.md) 自行获取。本仓库自有代码以 Apache-2.0 发布；衍生作品需保留 [`LICENSE`](LICENSE) 与 [`NOTICE`](NOTICE) 并标注修改。

---

## ⚠️ 免责声明

仅用于个人合法授权访问自有本地数据，不得用于未授权的数据访问。上游解密工具由第三方提供且未声明开源许可证，使用前请自行评估合规风险。
