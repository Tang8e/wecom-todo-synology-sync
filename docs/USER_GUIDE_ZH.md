# 企业微信待办 · 群晖协同版（v1.0）

本文件面向**用户**部署与日常使用，自包含，不依赖历史对话。

> **开源版说明**：本仓库为脱敏开源版本，不含任何证书、私钥、API Key、企业微信密钥或真实业务数据；部署前请先按第 3 节生成自有证书并填入自己的 DeepSeek API Key。

**定位**：把现有「电脑端（Windows 数据库全量读取）」与「手机端（Android 通知/无障碍采集）」合并为一套协同系统，服务端运行在群晖 Docker 中，统一通过 DeepSeek 整理待办并分发到各客户端；两端连不上群晖时自动退化为本机 DeepSeek 整理。

**数据纪律**：本项目**不含企业微信解密数据库，也不预置任何密钥**；服务端配置用 `${DEEPSEEK_API_KEY}` 环境变量传密钥，电脑端 `config.json` 的 `api.api_key` 支持直接填密钥或 `${DEEPSEEK_API_KEY}` 环境变量（若本机未设环境变量，直接填本机私有 Key 即可，勿外传）。所有密钥、证书与记录均由用户在本机/群晖生成并保存在映射目录或客户端私有目录。

---

## 前置：环境与版本要求（部署前核对）

### 0.1 服务端（群晖 Docker）

| 项目 | 要求 |
|---|---|
| 群晖 Docker | Container Manager（DSM 7.x）或 Docker Compose v2；宿主机需放行 **TCP 60443** |
| 运行时镜像 | `python:3.12-slim`（官方镜像，仅提供 Python 3.12 运行环境；服务端仅用标准库，无第三方 pip 依赖） |
| 架构 | amd64（x86_64）或 arm64，需与所拉镜像架构一致 |
| 端口/卷 | `60443:60443`；`/volume1/docker/wecom-todo/server:/app`（非 volume1 需改 compose） |
| 证书工具 | `openssl`（生成证书在本地执行；`gen_certs.py` 自动搜索 Git/PortableGit 自带 openssl） |
| 密钥传递 | 环境变量 `DEEPSEEK_API_KEY`（推荐），或写入映射目录 `server/config/server.json` |

### 0.2 电脑端（Windows）

| 项目 | 要求 |
|---|---|
| 操作系统 | Windows 10 / 11（需管理员权限读取企业微信进程内存与本地数据库）；企业微信桌面端需已登录运行 |
| Python | **3.12+**（`fetch_all.bat` 检测，需勾选 Add Python to PATH） |
| Python 依赖 | `pycryptodome>=3.19,<4`、`zstandard>=0.22,<1`（`fetch_all.bat` 自动检测并安装） |
| 上游采集工具 | 需自行放置到 `pc-client/collector/tools/`，见该目录 `PLACE_TOOLS_HERE.md` |
| 证书 | `pc-client/certs/`（PEM 无口令：`ca.crt` + `pc-client.crt/key`），由 `gen_certs.py` 生成 |
| TLS | 1.2+，mTLS 双向认证 |

### 0.3 手机端（Android）

| 项目 | 要求 |
|---|---|
| 系统版本 | **Android 8.0+**（minSdk 26，targetSdk 34，compileSdk 34） |
| JDK | **JDK 17**（编译用） |
| Gradle | **8.7**（`gradle-wrapper.properties` 指定） |
| Android Gradle Plugin | **8.5.2** |
| Kotlin | **1.9.24**（`jvmTarget = 17`） |
| 依赖库 | `androidx.core:core-ktx:1.13.1`、`androidx.appcompat:appcompat:1.7.0` |
| 工程路径 | **必须纯英文路径**（中文路径会导致 Kotlin 编译失败） |
| 权限 | 无障碍服务、通知使用权、忽略电池优化、通知显示消息详情；可选日历读写权限 |
| 当前版本 | `versionCode 27` / `versionName 0.2.25` |
| 证书 | `android-client/android/app/src/main/assets/ca.crt` + `phone-client.p12`（由 `gen_certs.py` 生成）；口令首次运行弹窗输入，仅存本机 |

### 0.4 公共依赖

- **DeepSeek API**：需自有 API Key 与可用额度（`https://api.deepseek.com/v1`，模型 `deepseek-chat`）；
- **TLS 最低版本**：1.2，双向证书认证 + 证书 SAN 主机名校验 + SHA-256 指纹白名单；
- **证书格式**：P12 采用 `PBE-SHA1-3DES` 与 `sha1` MAC，以兼容 Windows 与 Android KeyStore；
- **网络**：仅 TCP 60443（群晖）与 HTTPS 443（DeepSeek）出站。

---

## 开源版改动与路径说明（部署前必读）

本仓库是**脱敏开源版**，与作者本机私有版本相比，以下路径与内容已调整，部署时请按本节操作：

### 1. 上游采集工具已移除（许可证原因）

- `pc-client/collector/tools/` 下原有的 48 个微信/企业微信数据库解密脚本**已全部移除**。
- 来源：`https://github.com/kenchikuliu/wechat-local-backup-search`（WeChat Local Backup Search / WeChat 4.x Database Decryptor）。
- 该上游仓库**未声明任何开源许可证**，也没有 tag / release，README 仅写「仅用于学习和研究目的，用于解密自己的微信数据」，因此不随本仓库再分发。
- **上游版本（按 commit 追踪）**：参考主线提交 `53fbdd51ea036a170698cea751b8bcba7e311f5f`（2026-06-22）；自行获取时建议固定到该 commit 或核对兼容性。
- **上游依赖版本**：`pycryptodome>=3.19,<4`、`zstandard>=0.22,<1`（`fetch_all.bat` 自动安装）；上游完整 `requirements.txt` 另含 `protobuf>=4.25,<6` 等可选依赖。
- **需要你自行获取并放入 `pc-client/collector/tools/`**，最小文件集与调用关系见该目录下的 `PLACE_TOOLS_HERE.md`。若缺失，电脑端采集链（`fetch_all.bat` / `client.py` / `incremental_watch.py`）会报找不到脚本。
- 依赖：`pycryptodome>=3.19,<4`、`zstandard>=0.22,<1`（`fetch_all.bat` 会自动检测并安装）。

### 2. 路径与配置对应关系

| 项目 | 开源版取值 | 说明 |
|---|---|---|
| 群晖地址（3 处） | `https://your-nas.example.com:60443` | `pc-client/config.json:server.base_url`、`android-client/android/app/src/main/assets/config.json:server.base_url`、`AppPrefs.kt:DEFAULT_SERVER_URL`；须与自签证书 SAN 中的 `--dns` 一致 |
| DeepSeek API Key（3 处） | `YOUR_DEEPSEEK_API_KEY` / `${DEEPSEEK_API_KEY}` | 电脑端与安卓端填自己的 Key；服务端用环境变量 |
| 客户端标识（多处） | `pc-client` / `phone-client` | 原含姓名拼音的客户端标识已统一改名；`server/tools/gen_certs.py`、`README.md`、`AppPrefs.kt` 已同步，须与 `server/config/clients.json` 登记一致 |
| 身份与规则（3 处） | `Your Name` / `Your School` / `Class Teacher` + 通用规则 | `pc-client/config.json`、`server/config/server.json`、安卓 `assets/config.json` 的 `identity` 段 |
| 企业微信数据库目录 | `auto` | `pc-client/config.json:collect.wxwork_db_dir`；上游工具兼容副本由 `config.py:sync_tools_config()` 自动生成，相对路径自动补 `../../` 前缀 |
| 密钥/解密/导出路径 | `data/wxwork_keys.json`、`data/wxwork_decrypted`、`data/wxwork_export` | 相对 `pc-client/`；运行期生成，已加入 `.gitignore` |

### 3. 已移除的敏感与运行产物（不在仓库中）

所有 TLS 私钥 `*.key`、`*.p12`、证书 `*.crt`、企业微信密钥 `wxwork_keys.json`、解密聊天数据库 `data/wxwork_decrypted/*.db`、运行数据库 `state/client.db` 与 `server/data/todo.db`、客户端指纹白名单 `server/config/clients.json`、日志 `*.log`、编译产物 `*.apk`、Docker 镜像 `deploy/*.tar`，以及记载本机部署信息的 `AI修改说明.md`。

空目录以 `.gitkeep` 占位，`.gitignore` 已配置防止误提交；部署时用 `server/tools/gen_certs.py --force` 生成自有证书并自动登记白名单。详见 `OPENSOURCE.md`。

---

## 0. 需求对照表

| 需求 | 实现方式 |
|---|---|
| 1. 手机端/电脑端采集企微聊天记录生成待办，存储到群晖 Docker | 电脑端沿用原 `collector/tools` 只读解密导出；手机端沿用通知监听 + 无障碍；两端上报群晖，服务端持久化在映射目录 `server/data/` |
| 2a. 能连群晖：只采集、发群晖统一整理并分发 | `client.py` / `SyncCoordinator.kt` 探测 `/api/health` 通过 → 仅上报原始记录 → 群晖端 `triage.py` 调 DeepSeek → 各端 `GET /api/sync` 拉取分发 |
| 2b. 连不上群晖：本机自行采集 + DeepSeek 整理 | 探测失败 → 电脑端 `todo/ai_triage_api.py`、手机端 `DeepSeekClient.kt` 本地调用 DeepSeek；未上传记录留在 `state/outbox.json` / 手机 `captured.json`，恢复后自动补传 |
| 3. 每条原始记录带标记，待办与标记匹配，相同标记或相同消息内容特征值视为同一待办 | 见第 2 节「标记与合并规则」；服务端 `core/merge.py`、电脑端 `sync_client.py`、手机端 `LocalStore.kt` 三处一致执行 |
| 4. 标记本地计算 | 客户端本地 SHA-256 计算 `mk1` 整条记录标记与 `mc1` 正文特征值，不依赖网络与大模型；服务端只做一致性校验 |
| 5. Docker 只提供运行环境，程序/配置/记录全在映射目录 | `docker-compose.yml` 使用官方 `python:3.12-slim` 运行时镜像，不含任何项目代码；整个 `server/` 映射到 `/app`，含 `server.py`、`core/`、`config/`、`certs/`、`data/` |
| 6. 客户端与服务端双向证书认证 + 加密 | 自建本地 CA，mTLS（TLS 1.2+，`CERT_REQUIRED` + 客户端证书指纹白名单），服务端证书 SAN 校验，全部流量 HTTPS 加密 |

---

## 1. 目录结构

```
企业微信待办-群晖协同版/
├── README.md                        本文件
├── deploy/
│   ├── docker-compose.yml           群晖 Docker 编排（仅运行时镜像 + 卷映射）
│   └── Dockerfile.runtime           可选纯运行时镜像（不 COPY 任何项目代码）
├── server/                          ★ 整个文件夹映射到群晖 /app
│   ├── server.py                    mTLS HTTPS 服务端入口
│   ├── core/
│   │   ├── marker.py                mk1 标记算法（用于校验客户端上报）
│   │   ├── config.py                读取 config/ 与 certs/
│   │   ├── db.py                    SQLite 持久化（todo.db：raw_messages/todos/state_kv + 复合锁）
│   │   ├── store.py                 服务端状态与分发（原子 SQLite 事务、SSE 事件钩子）
│   │   ├── triage.py                统一 DeepSeek 整理 + 本地绑定标记
│   │   └── merge.py                 按标记检测合并（相同标记不合并）
│   ├── config/
│   │   ├── server.json              服务端唯一配置（DeepSeek、身份、合并参数）
│   │   ├── clients.example.json     白名单示例（gen_certs.py 运行后生成 clients.json）
│   ├── certs/                       空目录占位，运行 gen_certs.py 后生成证书
│   ├── data/                        todo.db（SQLite：原始消息/待办/状态）+ server.log
│   └── tools/
│       ├── gen_certs.py             一键生成 mTLS 证书并分发到两端
│       └── admin.py                 本机查看统计、手动整理、按标记重检待办
├── pc-client/                       电脑端（Windows）
│   ├── client.py                    统一入口：采集 → 在线/离线 → 同步
│   ├── config.json                  电脑端唯一用户配置（含 base_date 基准日、alert_sound）
│   ├── config.py / marker.py / sync_client.py / pc_db.py / sse_client.py / base_date_picker.py
│   ├── collector/                   采集链（增量监听 incremental_watch.py、直接读 SQL 入队 sync_db_to_inbox.py、轻量校对 light_check.py）
│   ├── todo/                        浮窗、AI 整理、进程锁
│   ├── analysis_tools/              数据库/表结构分析脚本
│   ├── certs/                       空目录占位，运行 gen_certs.py 后生成证书
│   ├── state/                       client.db（SQLite：待办与账本）+ 日志
│   ├── fetch_all.bat / stop_all.bat 一键启动 / 停止
│   └── data/                        运行时生成：明文密钥、解密库、导出消息（敏感，只留本机）
├── android-client/                  手机端（Android 8.0+）
│   ├── android/                     Kotlin 工程（MarkUtil / SyncClient / SyncCoordinator / SseClient / TodoNotifier / LocalDb）
│   ├── certs/                       空目录占位，运行 gen_certs.py 后生成证书
│   ├── apk/                         编译产物放置目录
│   ├── grant_phone_permissions.py / 手机权限一键开启.bat
│   └── android/app/src/main/assets/ config.json（ca.crt / phone-client.p12 需 gen_certs.py 生成）
└── tools/                           （预留用户自定义脚本）
```

---

## 2. 标记与合并规则（核心机制）

### 2.1 本地标记算法 `mk1` 与正文特征值 `mc1`

**每条原始聊天记录在采集端本地计算标记与特征值**，不经过网络、不经大模型。三端（服务端 `server/core/marker.py`、电脑端 `pc-client/marker.py`、手机端 `MarkUtil.kt`）算法完全一致：

```
norm(s) = 连续空白折叠为单空格 + 去两端空格
seed    = "mk1" + "\x1f" + "wecom" + "\x1f" + norm(session)
          + "\x1f" + norm(sender) + "\x1f" + norm(content)
          + "\x1f" + norm(time)[:16]        # 精确到分钟
mark    = "mk1:" + SHA256(seed.encode("utf-8")).hexdigest()[:24]

content_seed = "mc1" + "\x1f" + "wecom" + "\x1f" + norm(content)
content_mark = "mc1:" + SHA256(content_seed.encode("utf-8")).hexdigest()[:24]
```

- 字段来源：电脑端 `session/sender/content/time` 来自解密导出；手机端对应 `source_hint/sender_hint/text/time`。
- `mk1` 时间取到分钟；手机端通知采集会先拆出群通知常见的「发送人：正文」前缀，并把通知真实时间 `sbn.postTime` 与采集时刻对比取更早者（无通知时间时按采集时间），尽量与电脑端原始消息时间对齐。
- `mc1` 仅由消息正文算出，使手机端与电脑端采到同一条消息时即使会话名、发送人、时间不同，也得到**相同正文特征值**，可按内容合并为同一待办。
- 服务端收到记录后会**重算校验** `mark` 与 `content_mark`，不信任客户端自报值；`mark` 校验失败直接拒绝（不计入待办）。

### 2.2 待办与标记匹配

大模型只输出 `{"id": "...", "text": "..."}`（禁止跨 id 合并、禁止编造 id）。程序按 `id` 找到对应原始记录，**在本地把该记录的 `mark` 绑定到待办**：

```json
{
  "id": "mk1:9f2c1a...",
  "mark": "mk1:9f2c1a...",
  "content_mark": "mc1:7b3e0d...",
  "source_msg_id": "R:1246086413:14517",
  "text": "组织学习党风廉政学习材料之十一",
  "source": "示例工作群·发送人",
  "time": "2026-12-23 10:18:22",
  "date": "2026-12-23",
  "done": false,
  "origin": "server"
}
```

待办 `id` 直接等于 `mark`，保证一条原始记录至多对应一条待办，且随时可核对。

### 2.3 合并时按标记检测

`server/core/merge.py`、`pc-client/sync_client.py`、`android-client/.../LocalStore.kt` 均执行：

1. **标记匹配检查**：聊天记录标记（`mk1:`）必须存在于原始聊天记录标记表中；若 `mk1` 因跨端去重未入库但 `mc1` 已存在于服务端原始记录表，也视为同一条原始记录。不匹配 → 拒绝合并并记录 `unmatched_mark`。**手动添加的待办**（`manual:` 标记）没有对应聊天记录，使用独立命名空间，免除此项校验。
2. **相同标记或相同消息内容特征值不合并**：若该 `mark` 已存在（`duplicate_mark`），或 `content_mark` 与已有待办相同（`duplicate_content`）→ 直接跳过，**不覆盖正文、不拼接内容、不生成第二条**，即「聊天记录特征值和群晖端已有聊天记录特征值相同，视为同一待办」。
3. **勾选状态单独实时同步**：电脑端浮窗和手机端勾选后会立即 `POST /api/todos/state` 按 `mark` 广播；离线时本地暂存，恢复在线自动补传。服务端写 `todos` 表与 `done_overrides`，各端按 `done_overrides` 更新勾选状态，避免「勾选完成」被误判为重复合并。
4. **待办显示顺序**：服务端、电脑端浮窗、手机端列表均按时间倒序（最新在前）。

手动待办标记算法：`manual:` + SHA256(`manual-todo-v1` + client_id + text + time[:19])[:24]，三端一致；在线经 `POST /api/todos/manual` 同步分发，离线暂存补传，恢复后按原标记去重不重复。

因此：在线统一整理生成的待办、离线本机生成的待办、另一台客户端补传后服务端重新分发的待办，三者相遇时都靠标记严格去重，不会重复或串扰。

---

## 3. 部署顺序（推荐按 3.1 → 3.2 → 3.3 → 3.4 执行）

### 3.1 生成双向 TLS 证书（在电脑端项目根目录执行）

Windows 直接双击项目根目录的 **`tools\一键生成证书.bat`** 即可（按提示输入群晖局域网 IP、域名、证书口令；已自动定位 Git / PortableGit 自带的 `openssl.exe`，无需手动配 PATH）。

也可在 Git Bash / 群晖 SSH / 命令行手动执行：

```bash
python server/tools/gen_certs.py --nas-ip 192.168.1.100 --dns your-nas.example.com --password "你的证书口令" --force
# 若自动定位不到 openssl，可显式指定：--openssl "C:\Program Files\Git\usr\bin\openssl.exe"
```

脚本会自动搜索 `openssl`（`--openssl` > `OPENSSL_EXE` 环境变量 > PATH > Git/PortableGit 安装目录）；p12 采用 `PBE-SHA1-3DES` 与 `sha1` MAC 导出，兼容 Windows 与 Android KeyStore 导入。

- 开源版**不预置任何证书或私钥**，请在执行 `gen_certs.py` 时填自己的 `--nas-ip`、`--dns` 和强口令；程序与配置文件均不内置证书口令，手机端口令由首次运行时输入并仅保存在本机。
- 把 `--nas-ip` 改成**群晖 NAS 实际局域网 IP**，`--dns` 填公网访问域名（示例 `your-nas.example.com`）；**客户端主机名校验要求域名必须出现在服务端证书 SAN 中**，否则 HTTPS 连接会报 `CERTIFICATE_VERIFY_FAILED`。
- 生成结果全部在 `server/certs/`：`ca.crt/ca.key`、`server.crt/key`、`pc-client.crt/key/p12`、`phone-client.crt/key/p12`、`admin.crt/key/p12`。
- 自动把客户端证书指纹写入 `server/config/clients.json` 白名单，并分发到 `pc-client/certs/` 与 `android-client/certs/` 及手机端 `assets/`（**不含私钥 `.key`**）。
- **更换群晖 IP / 重新签发**时加 `--force`；`ca.key` 是根私钥，务必保管好，不要外发。
- 证书默认有效期 10 年；**两端均不内置客户端 p12 口令**：电脑端使用 PEM 证书（`pc-client.crt/key`）无需口令，手机端 Android KeyStore 加载 p12 时需首次运行弹窗输入生成证书时的口令，仅存本机并可在设置页修改。

### 3.2 群晖 Docker 部署

1. 在群晖 File Station 建目录 `/docker/wecom-todo/`，把整个 `server/` 文件夹上传过去，最终结构为：
   ```
   /volume1/docker/wecom-todo/server/
     ├── server.py   core/   config/   certs/   data/   tools/
   ```
2. 把 `deploy/docker-compose.yml` 放到 `/volume1/docker/wecom-todo/docker-compose.yml`，确认卷映射指向上述 `server` 目录（默认即 `/volume1/docker/wecom-todo/server:/app`）。若群晖存储池不是 volume1，请修改该行。
3. 在群晖「Container Manager → 项目 → 新增」选择该目录，或 SSH 执行：
   ```bash
   cd /volume1/docker/wecom-todo
   export DEEPSEEK_API_KEY="sk-你的DeepSeek密钥"
   docker compose up -d
   ```
   - 推荐用环境变量传密钥（对应 `server/config/server.json` 的 `"api_key": "${DEEPSEEK_API_KEY}"`）；也可直接在映射目录的 `server.json` 里填明文（**注意权限**）。
   - 镜像只用官方 `python:3.12-slim`，容器里**没有**任何后端代码或数据；如需离线构建纯运行时镜像，可把 compose 中 `image:` 换成 `build: ./` 并用 `deploy/Dockerfile.runtime`。
   - **离线导入（开源版需自行准备镜像）**：开源版不含预打包的 `deploy/wecom-todo-runtime.tar`。若群晖无法联网拉 `python:3.12-slim`，先在有网机器执行 `docker pull python:3.12-slim` → `docker save -o wecom-todo-runtime.tar python:3.12-slim`，再把 tar 传到群晖执行 `docker load -i wecom-todo-runtime.tar`；ARM 机型请改用对应架构镜像并相应调整 compose 中的 `image:`。
4. 路由器/群晖将公网 **TCP 60443** 映射到容器 60443，放行群晖防火墙 TCP 60443；**公网暴露务必先阅读第 7 节安全防护方案**。
5. 查看日志：`docker logs -f wecom-todo-server`，或直接看映射目录 `server/data/server.log`。

### 3.3 电脑端配置与运行

1. 编辑 `pc-client/config.json`：
   - `server.base_url` 填 `https://your-nas.example.com:60443`（域名必须在 `server.crt` 的 SAN 内）；
   - `server.client_id` 填 `pc-client`（与 `clients.json` 登记一致）；
   - `api.api_key` 填自己的 DeepSeek Key 或 `${DEEPSEEK_API_KEY}`（仅离线方案 b 使用）；
   - `identity`、`base_date`、`collect` 按原项目习惯设置。
2. 确认 `pc-client/certs/` 下有 `ca.crt`、`pc-client.crt`、`pc-client.key`。
3. 双击 `pc-client/fetch_all.bat`（会自动请求管理员权限；**密钥按需刷新**：已有 `data/wxwork_keys.json` 且解密正常时跳过全量内存扫描，仅当密钥缺失或解密失败时自动重扫；需要手动重扫可运行 `fetch_all.bat --refresh-keys` 或 `py -3 client.py --refresh-keys --once`，然后执行一轮采集同步并启动常驻进程与待办浮窗）。
4. 查看状态：`py -3 client.py --status`；停止：`stop_all.bat`。

### 3.4 手机端配置与编译

1. 编辑 `android-client/android/app/src/main/assets/config.json`：
   - `deepseek.api_key` 填自己的 DeepSeek Key（仅离线方案 b 使用）；
   - `server.base_url` 填 `https://your-nas.example.com:60443`；
   - `server.client_id` 填 `phone-client`；
   - `server.p12_password` 留空（口令不内置，首次运行弹窗输入并仅保存在本机）；
2. 确认 `assets/ca.crt` 与 `assets/phone-client.p12` 已由 `gen_certs.py` 生成。
3. **中文路径会导致 Kotlin 编译失败**：把 `android-client/android/` 复制到纯英文路径（如 `C:\build\wecom_v2\android`）再编译，产物复制回 `android-client/apk/`。需自行安装 JDK 17、Android SDK 34 与 Gradle 8.7（版本见「前置：环境与版本要求」），编译命令：`gradle assembleDebug --offline`（首次需联网解析依赖），产物为 `app/build/outputs/apk/debug/app-debug.apk`。
   - 应用图标：奶白色背景（`#FFFDF5`）+ 蓝色对勾，源码在 `android-client/make_app_icon.py`，可用 `python make_app_icon.py <对勾图片.png>` 重新生成各密度图标。
4. 安装 APK 后，用 `手机权限一键开启.bat`（ADB）或 App 内权限引导开启无障碍、通知使用权、电池白名单；企业微信端开启「通知显示消息详情」「电脑登录时手机通知」。
   - 设置页「权限与设置」会区分无障碍「已开·运行中 / 已开·未连接 / 未开」；若显示「已开·未连接」，多为小米/荣耀等机型的「受限设置」拦截，需关闭纯净模式并在应用详情允许受限设置后重启，或关闭再打开一次无障碍开关。
   - 无障碍采集同时监听窗口事件与 `event.source` 事件源根节点，并过滤按钮描述、群名与输入框提示等界面噪声；若某机型 `rootInActiveWindow` 返回空，会通过事件文字兜底。点 ⋮ →「查看日志」可见置顶的 `[a11y]` 诊断行（事件数、根节点来源、可见文字、右气泡跳过、新增条数与跳过自己）。
   - 自己发送的消息不采集：以聊天窗口内**靠右消息气泡**为主判据（只取文本节点，排除宽度超过窗口 80% 的容器与顶部/底部界面区），并参考通知通道拆出的发送人是否与 `identity.self_names`（或身份描述中的本人姓名）精确一致。正文里提到本人姓名（例如「某老师请个假」）不会被误过滤；仅当节点树完全取不到时才退化为事件文字加事件源坐标判断，策略为宁可漏排自己、不误排他人。
   - 发送人识别：通知通道从「发送人：正文」拆出发送人后，按正文特征值回填到同内容的屏幕文字采集记录，并参与 `mk1` 标记计算，保证两通道 `sender` 一致；依赖企业微信「通知显示消息详情」，无法可靠判断时留空不猜测。
   - 时间规则：手机端同时采集通知与屏幕文字，取「采集时间 + 通知时间」中更早者（通常即通知真实时间），没有通知时间时按采集时间；通知内容会拆出「发送人：」前缀与电脑端字段对齐。
5. App 设置页可修改群晖地址、客户端标识、证书口令，点「立即同步」可手动验证 mTLS 连接；状态显示「在线（mTLS）·服务端统一整理」即走方案 a，显示「离线」即自动走方案 b。

---

## 4. 接口与数据流（方案 a）

```
电脑端 / 手机端                         群晖 Docker 服务端（mTLS 双向证书）
  采集聊天记录                                    │
  本地计算 mk1 标记 + mc1 正文特征值               │
       │  POST /api/messages（含 mark/content_mark）>│ 重算校验 → 按 mark 与 mc1 去重存入 data/todo.db 的 raw_messages 表
       │                                           │ 达标后 core/triage.py 调 DeepSeek
       │                                           │ 按 id 本地绑定 mark/mc1 → core/merge.py 按标记与内容检测合并
       │  GET  /api/sync?since_seq=N <─────────────│ 写入 data/todo.db 的 todos 表，分配 seq 分发
       │  ← 新待办 + done_overrides                 │
  本地按 mark/mc1 合并（相同视为同一待办）          │
       │  POST /api/todos/state（mark, done） ────>│ 广播勾选状态给所有客户端
```

服务端日志 `server/data/server.log` 只记时间、条数、token、状态与错误码，**不记聊天正文、标记或密钥**。

---

## 4.1 手动添加待办（两端均支持）

- **电脑端**：浮窗顶栏右侧 **「＋」** 按钮，或浮窗右键菜单「手动添加待办」；也可命令行 `py -3 client.py --add "周五前交材料"`。
- **手机端**：右上角 ⋮ 菜单 →「手动添加待办」，输入内容点「添加」。
- 行为：立即写入本机待办列表（`source=手动添加`，`origin=manual`）；连着群晖时自动同步并分发到其他客户端，离线时暂存 `state/manual_outbox.json` / 手机 `manual_pending.json`，恢复连接后自动补传。
- 手动待办与聊天记录待办、两端重复添加均按标记去重，**相同标记不合并**，勾选完成状态同样跨端同步。

---

## 4.2 三分区、编辑/删除、完成时间与已发送去重（当前版本）

- **三页显示**：手机端顶部「待办 / 已完成 / 已删除」三页；电脑端浮窗顶部同样为「待办 / 已完成 / 已删除」三页切换。勾选完成立即移入「已完成」，在「已完成」取消勾选回到「待办」；删除为软删除，进入「已删除」，点「恢复」（电脑端「↩」）还原删除前的勾选状态并回到原来的排序位置。
- **排序与显示**：各页先按**待完成时间（完成时间）降序**，没有待完成时间的按**采集时间降序**；有完成时间时显示为「`YYYY-MM-DD HH:MM 事项`」，无完成时间时只显示事项。手动添加与编辑待办时，完成时间通过下拉/日期时间选择器点选（可一键清除），无需手打；电脑端命令行也可 `py -3 client.py --add "事项" --due "2026-12-28 16:00"`。
- **DeepSeek 自动提取完成时间**：提示词要求模型从聊天记录中识别明确截止/完成时间并输出 `due_time`（没有则不返回）；服务端/离线端在 `due_time` 为空时自动填写该条消息的**信息采集时间**，重连群晖后同样按此规则处理，保证两端一致。
- **群晖连接状态**：电脑浮窗顶栏显示「● 群晖在线 / ○ 群晖离线」，手机主页面三页上方显示「● 群晖在线（mTLS） / ○ 群晖离线（点击重连）」，点击可直接触发同步。
- **电脑端异常日志**：`pc-client/log/YYYY-MM-DD.log` 自动记录运行异常与堆栈（不含聊天正文、标记或密钥），启动脚本 stderr 也追加到 `log/startup_stderr.log`，出问题时直接把 `log/` 目录交给 AI 分析即可。
- **编辑与删除同步**：手机端每条待办右侧「编辑」「删除」（长按亦删除）、已删除页「恢复」；电脑端浮窗每条待办右侧「✎」「✕」、已删除页「↩」。变更经 `POST /api/todos/update` 立即同步，离线暂存恢复后补传；服务端记入 `todo.db` 的 `done_overrides` 与 `suppressed_marks` 并随 `/api/sync` 分发。
- **编辑/删除后不再采集**：客户端与服务端都把编辑/删除过的标记（及正文特征值 `mc1`）记入抑制账本，后续重新采集、重连补传或原始记录表被裁剪后再次上报，都不会重新生成待办或发给 DeepSeek。
- **聊天正文自动去掉「@所有人」**：开头、中间、末尾、出现多次的「@所有人 / ＠所有人」（含 `@ 所有人`、带冒号/逗号、包在括号里等变体及残留标点）均在计算标记前统一清洗；`mk1` / `mc1` 是**基于去掉「@所有人」后的正文**计算的，因此带与不带该字样的同一条消息会得到相同标记，且待办正文不显示该字样。
- **跨群同一通知按一条算**：在 `mk1`/`mc1` 精确去重之外，三端还做近似正文去重——去标点空白后完全相同，或 10 分钟内、班级指向一致且编辑距离相似度 ≥ 0.88 的聊天待办视为同一条消息，不重复生成；服务端启动与 `--rebuild` 会自动清理历史重复。
- **DeepSeek 已发不重发**：调用 DeepSeek 之前先写 `deepseek_sent` 账本（手机 `local.db`、电脑 `client.db`、服务端 `todo.db` 的 `state_kv`），客户端重连与服务端重启后不会把已发送过的聊天记录再发一次；调用失败同样不重试发送。
- **新待办提示**：电脑端收到新待办时顶栏闪 3 下、显示「+N 条新待办」并播放系统提示音（`config.json` → `collect.alert_sound` 可关），鼠标划入浮窗即清除提示并同步「已查看」；手机端通知栏常驻显示未完成待办汇总，完成时自动消失，收到新待办时另弹瞬时提示；任一端查看后按基准日组合同步已查看状态，另一端同步清除提示。详情见第 9 节。
- **DeepSeek 余额显示**：电脑端与手机端均用**本地 Key** 直连 DeepSeek `/user/balance` 查询余额（只读、不计费），显示在电脑浮窗与手机端「我的一天」标题后；手机端 Key 在「权限与设置」页填写并保存于本机（改 Key 无需重编 APK），启动、每 30 分钟及保存设置后自动刷新，点击标题可手动刷新，余额低于阈值显示「余额不足」。
- **待办添加到日历**：手机端长按待办弹出菜单，选「日历」，点一下把该待办写入 Android 系统日历（优先用 `due_time`，无完成时间则用采集时间并提示），按待办 `mark` 防重复添加；待办勾选完成或删除时自动移除对应日历事件。首次使用需授予日历读写权限。
- **服务端重建自愈与状态仲裁**：若群晖服务端数据库被清空/重建（`/api/sync` 无待办），电脑端与手机端会自动把本地已有待办（含勾选、编辑、完成时间）通过 `POST /api/todos/sync`（兼容旧接口 `/api/todos/restore`）按 `mark` 回推到服务端；每条待办带 `state_changed_at`（最后状态变动时间，epoch 秒），服务端与客户端按该时间仲裁合并账本，忽略空正文，再重新拉取分发，避免两端回退或失联。

---

## 5. 使用与验收清单

| 检查项 | 操作 | 预期 |
|---|---|---|
| 证书与白名单 | 运行 `gen_certs.py` 后查看 `server/config/clients.json` | `allowed_fingerprints` 含 pc-client / phone-client / admin 三项 |
| 服务端启动 | `docker logs wecom-todo-server` | 出现 `群晖服务端启动：mTLS 0.0.0.0:60443` |
| 无证书拒绝 | 不带客户端证书访问 `https://your-nas.example.com:60443/api/health` | TLS 握手失败（服务端 `CERT_REQUIRED`） |
| 未登记证书拒绝 | 用非白名单证书访问 | HTTP 403 `客户端证书未在允许名单中` |
| 电脑端在线 | `py -3 client.py --status`；双击 `fetch_all.bat` | 显示在线；`client.db` 的 `mode.json` 键 `mode=online`；`client.db` 的 `todos` 表出现服务端待办（含 `mark`） |
| 电脑端离线 | 临时关闭群晖容器后跑 `client.py --once` | `mode=offline`；本机 DeepSeek 整理；原始记录进入 `state/outbox.json` |
| 恢复补传 | 重启群晖容器后跑 `client.py --once` | `outbox.json` 清空；服务端按标记去重，待办不重复 |
| 手机端在线 | 写入测试采集 → 点「立即同步」 | 提示「群晖在线：上传 N 条，分发新增 M 条待办」 |
| 手机端离线 | 关 Wi-Fi 或停容器 → 攒批/点「+」 | 提示「群晖离线…本机整理」，待办带 `mark`，待补传数 > 0 |
| 同标记/同内容不合并 | 同一条原始记录分别由电脑端和手机端上报，或重复运行 | `server.log` 出现 `同标记跳过 N` 或 `同内容跳过 N`；待办只有一条 |
| 勾选同步 | 在电脑端浮窗或手机端勾选一条待办 | 立即 `POST /api/todos/state`，群晖 `done_overrides` 更新，另一端下次同步后同样勾选；离线时自动补传 |
| 待办排序 | 打开电脑端浮窗与手机端待办列表 | 各分区均按待完成时间降序，无待完成时间按采集时间降序；有完成时间的显示为「完成时间 事项」 |
| 手动添加 | 电脑端点浮窗「＋」或手机端 ⋮ →「手动添加待办」 | 两端立即显示该待办；在线时另一端同步可见，离线时恢复连接后补传且不重复 |
| 三页与恢复 | 手机端勾选完成/删除，再在「已完成」取消勾选、「已删除」点恢复 | 完成后进入「已完成」，取消勾选回到「待办」；删除后进入「已删除」，恢复后回到原位置，两端同步 |
| 编辑/删除不再采集 | 编辑或删除一条待办后重新采集同一条聊天记录、重连客户端或重启服务端 | 不重新生成待办，也不重复发送 DeepSeek |
| 已发送不重发 | 重连手机/电脑客户端或重启群晖容器 | `deepseek_sent` 账本保留，已发过的聊天记录不重复调用 DeepSeek |

---

## 6. 常见问题

| 症状 | 排查 |
|---|---|
| `证书缺失：...server.crt` | 先运行 `server/tools/gen_certs.py`，并把 `server/certs/` 一并上传到映射目录 |
| Python 报 `CERTIFICATE_VERIFY_FAILED` | 群晖 IP 与 `server.crt` SAN 不一致；用 `--nas-ip 实际IP --force` 重新签发并分发到两端 |
| Android 报 `证书校验失败` | 确认 `assets/ca.crt`、`assets/phone-client.p12` 与本机设置页输入的证书口令一致，且手机系统时间正确 |
| HTTP 403 客户端证书未登记 | 重新运行 `gen_certs.py` 更新 `clients.json` 并重启容器 |
| 在线时没有生成待办 | 查看 `server/data/server.log` 与 `server.json` 的 `deepseek.api_key` / `DEEPSEEK_API_KEY` 环境变量 |
| 离线时没有生成待办 | 查看 `pc-client/state/client.log` 或手机 App「查看整理日志」；确认本地 DeepSeek Key 与余额 |
| 编译 Android 报找不到源文件 | 中文路径问题，复制到纯英文路径编译（见 3.4） |
| 无障碍显示已开但采不到聊天文字 | 看「权限与设置」是否为「已开·运行中」；「已开·未连接」先解除受限设置并重启；再看 ⋮ →「查看日志」置顶 `[a11y]` 诊断行确认根节点来源与新增条数（见 3.4） |

---

## 7. 公网暴露（TCP 60443 / your-nas.example.com）安全防护方案

当前已将服务端 `tls.port`、Docker 映射、两端 `base_url` 统一改为 **60443**，域名 **`your-nas.example.com`**，服务端证书 SAN 已包含该域名。端口映射到公网后，聊天记录会经公网传输（已全程 TLS 1.2+ 加密 + 双向证书认证），建议按优先级叠加以下防护：

### 7.1 已内置的服务端防护（默认生效）
| 防护 | 位置 | 说明 |
|---|---|---|
| 双向证书认证 mTLS | `server/server.py` `CERT_REQUIRED` | 没有本 CA 签发客户端证书的 TCP 连接在 TLS 握手阶段即被拒绝，端口扫描/爆破拿不到任何 HTTP 响应 |
| 客户端证书指纹白名单 | `server/config/clients.json` `enforce_allowlist=true` | 即使证书由本 CA 签发，未登记 SHA-256 指纹仍返回 403；丢手机/换电脑时删除对应指纹即可吊销 |
| 请求体上限与路径白名单 | `tls.max_body_bytes=8MB`、固定 `/api/*` 路由 | 防超大包与路径探测 |
| 请求速率限制 | `security.rate_limit_per_min=120` | 按客户端证书指纹限流，异常刷接口返回 429 |
| 日志脱敏 | `server/data/server.log` | 只记时间、条数、token、错误码，不记聊天正文、标记或密钥 |

### 7.2 强烈建议追加的网络层防护（按收益排序）
1. **优先用 VPN 替代直接公网映射**：在群晖上开 WireGuard / Tailscale，两端连 VPN 后访问 `https://your-nas.example.com:60443`（或内网 IP），路由器**不映射 60443 到公网**，这是最稳妥的做法。
2. **来源 IP 白名单**：若必须直连公网，在路由器/群晖防火墙只允许常用网络（家里、学校）的固定出口 IP 访问 TCP 60443，其余全部丢弃；配合群晖 DSM「控制面板 → 安全性 → 自动封锁」防暴力扫描。
3. **只开 TCP 60443，关闭其他 DSM 端口的公网映射**，并开启 DSM 双因素认证、自动更新 `python:3.12-slim` 镜像。
4. **证书与口令管理**：
   - 正式使用前用**自己的强口令**运行 `tools\一键生成证书.bat`（会自动加 `--force` 重签），并重新编译/分发 APK 与电脑端证书；
   - `ca.key` 与 `admin` 证书**只留本机**，绝不放到联网客户端；
   - 建议每 1~2 年轮换证书；怀疑泄露时立即 `--force` 重签并更新 `clients.json` 白名单（旧证书全部作废）。
5. **如需经 Cloudflare 等 CDN**：注意普通 CDN 代理会终止 TLS，**无法透传 mTLS**；要么直连 TCP（推荐），要么用 Cloudflare Tunnel / Spectrum 且保持客户端证书透传，否则双向证书认证会失效。
6. **监控与隐私清理**：定期查看 `server/data/server.log` 中的 403/429 记录；`server/data/todo.db` 的 `raw_messages` 表保存原始聊天记录，可按需定期清理已整理记录（保留 `todos` 表即可）。

### 7.3 域名解析提示
`your-nas.example.com` 需能解析到群晖公网入口（DDNS 或 A 记录），且**服务端证书 SAN 必须包含该域名**（当前已配置 `DNS:your-nas.example.com`）。如果之后换域名，必须重新运行 `gen_certs.py --dns 新域名 --force`，否则客户端会报证书主机名不匹配。

---

## 8. 合规与风险边界

1. 电脑端从 `WXWork.exe` 进程内存提取密钥属**非官方读取**，可能违反服务条款或公司终端管控，仅用于本人自有设备与账号。
2. 手机端只用 Android 官方无障碍与通知监听 API，无 Root、无 Hook、不修改企业微信、不自动发消息；高敏感权限请仅在专用手机启用。
3. 启用 DeepSeek 会把聊天内容发往外部 API（在线为群晖端统一发送，离线为客户端直接发送），请确认符合所在单位的数据合规要求。
4. `ca.key`、服务端私钥、企业微信明文密钥与数据库、含 API Key 的配置文件与 APK 均属敏感文件，**只留本机与自有群晖，禁止外发或上传公开仓库**。
5. 公网映射 60443 后，任何能连通该端口的设备都会尝试握手；依靠 mTLS + 指纹白名单 + 网络层来源限制，不要把 `ca.key`、`admin` 证书或白名单放宽为 `enforce_allowlist=false`。

---

## 10. 数据回收、每日备份与连接保活

### 10.1 数据回收机制（沿用上限裁剪，不做单独归档）

系统采用「到达上限自动裁剪最老记录」的回收策略，**不另建归档表**；需要长期留存的请依赖 10.2 的每日备份。

| 存储位置 | 上限 | 裁剪规则 |
|---|---|---|
| 服务端 `todos` | `server/config/server.json` → `merge.max_todos = 2000` | 超限时**优先保留未完成待办**，再从已完成/已删除里按排序保留剩余名额，超出部分静默丢弃 |
| 服务端 `raw_messages` | `merge.max_raw_messages = 20000` | 按接收顺序只保留最新 20000 条原始聊天记录，最老的静默丢弃 |
| 服务端各类账本 | `done_overrides` / `suppressed_marks` 各 5000、`deepseek_sent` 50000 | 按 `ts` 保留最新条目；防止重复发送 DeepSeek 与编辑/删除后复活的账本不会随聊天记录一同删除 |
| 手机端 `local.db` | `MAX_TODOS = 300`、`MAX_CAPTURED = 500` | 超限时从头部（最老）裁剪 |
| 电脑端 `client.db` | `MAX_OUTBOX = 2000`、`MAX_SEEN = 30000` | 待补传队列与去重账本按上限裁剪 |

说明：服务端 `get_sync` 已改为 SQL 条件查询（`WHERE date >= 基准日 AND seq > 游标`），配合 `(date, seq)` 复合索引与 `COUNT(*)` 统计，不再全表加载待办与原始消息，回收后查询开销保持恒定。三端均不允许空正文待办：入库/编辑/回推时拒绝空正文，并自动清除本地已有的空正文条目。

### 10.2 每日自动备份

- 服务端启动后台线程，每天 **03:00**（群晖本地时间）执行一次 `VACUUM INTO` 一致性快照，输出到 `server/data/backups/todo-YYYY-MM-DD.db`（随映射目录持久化），自动保留**最近 7 份**，Linux 下权限 `0600`。
- 备份日志只记文件名与大小，不记聊天正文；如需长期留存可自行把备份目录同步到外部存储。

### 10.3 SSE 连接保活与僵尸连接清理

- 服务端每 25 秒发注释心跳 `: ping` 保活，客户端读超时 75 秒、断线 2 秒重连并补同步。
- 为发现 TCP 半开连接（心跳写入成功但对端已消失），电脑端与手机端在 SSE 期间**每 60 秒主动请求一次 `/api/health`** 续命；服务端每 30 秒扫描，清除**超过 150 秒无任何主动请求**的 SSE 连接，避免僵尸线程堆积。

---

## 9. 基准日、SSE 即时同步与增量采集

### 9.1 基准日（首次运行必选）

- **新设备或重装第一次运行时必须选择基准日**，格式 `YYYY-MM-DD`（年 / 月 / 日选择，限定 2026–2035）：电脑端弹 `base_date_picker.py`（浮窗右键「设置基准日」可改），手机端弹 `DatePickerDialog`（菜单「设置基准日」可改）。
- **双向按基准日过滤**：电脑端与手机端上报聊天记录、状态更新时只同步基准日之后的内容；`/api/sync?base_date=YYYY-MM-DD` 与 `/api/messages`、`/api/todos/update`、`/api/todos/sync` 均按基准日过滤；手机端界面展示也按基准日过滤，非首次修改基准日时清理本地早于基准日的旧待办并重置同步游标。
- **服务端数据不按基准日删除**：服务端仍保留全量 `todos` 与 `stats`，各端按自己的基准日呈现不同视图；直接读 SQL 的采集窗口也严格取 `max(基准日, 近 30 天)`，绝不扫基准日之前的数据。
- **已查看进度按基准日分组**：服务端 `seen_by_base_date[base_date]` 记录每个基准日组的已查看 seq；基准日相同的两端仍互相清除提示，基准日不同则互不影响，不会误清未查看待办提醒。

### 9.2 SSE 即时同步（内容与状态秒级）

- 服务端 `GET /api/events?since_seq=N` 提供 SSE 长连接，复用 mTLS 与证书白名单，不新增端口；25 秒注释心跳 `: ping` 保活，事件只带 `{"seq","kind"}`（不含聊天正文）。
- 待办写入、状态变更、已查看进度落盘后立即广播；电脑端 `sse_client.py` 与手机端 `SseClient.kt` 收到事件即时增量同步，读超时 75 秒、断线 2 秒重连，且**每次连接/重连先补一次 `/api/sync`** 防止漏事件。
- 客户端 `since_seq` 超前于服务端（例如服务端被重置）时自动回退为全量，避免永久失联；手机端 SSE 仅在前台运行，退后台断开省电。

### 9.3 增量采集与轻量校对

- **日常 5 秒增量**：`collector/incremental_watch.py` 轻量检查企业微信数据库目录 `.db` 的 mtime/size（<1 ms），有变化才跑增量链：`decrypt_wxwork_db.py --incremental` → `sync_db_to_inbox.py` → `client.py --sync-only`。
- **直接读 SQL、不生成中间 JSON**：`sync_db_to_inbox.py` 直接从解密后的明文 SQLite 按 `send_time` 读取，复用 `_build_message` 与 `normalize` 保证 `mark/mc1` 与旧链路逐项一致；SQL 下界取 `max(base_ts, last_send_time - 60)`，日常只处理**上次之后的新增量**（回退 60 秒防同秒/延迟写入），单次约 0.05～0.3 秒。
- **30 分钟轻量校对**：`collector/light_check.py` 只做 SQL 聚合 `COUNT(*), MAX(send_time)`（窗口取 `max(基准日, 当前时间 - 30天)`，几毫秒）。仅当「消息数增加但最大 `send_time` 未推进」（有迟到/补录消息）时，才触发一次该滑动窗口内的全量入队；窗口不随年限增长、不扫基准日之前。
- **失败退避与兜底**：增量链失败时指数退避至 60 秒，避免服务端不可达时反复超时探测；采集密钥按需刷新，解密失败才全量重扫进程内存。

---

## 11. 关于本应用、关注与赞赏

手机端「权限与设置 → 关于本应用」展示应用名称、版本号、作者、开源项目地址与**开源协议（Apache-2.0）**，并提供「关注公众号」「赞赏支持」两个入口，点击可查看对应二维码（长按识别或保存）。

本项目自有代码遵循 [Apache License 2.0](../LICENSE)，版权与适用范围见 [NOTICE](../NOTICE)：允许自由使用、修改与商用，需保留版权/协议文本/NOTICE 并标注修改；不包含任何担保，且不包含未随仓库分发的上游采集工具。

作者：**躺师傅学会了摸爬滚打** · 开源地址：<https://github.com/Tang8e/wecom-todo-synology-sync>

| 关注公众号 | 赞赏支持 |
|---|---|
| ![关注公众号](../docs/images/qr_wechat_official.png) | ![赞赏支持](../docs/images/qr_donate.png) |

> 赞赏完全自愿，项目始终可免费使用。