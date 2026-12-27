# Open-Source Notes / 开源说明

This is a **sanitized open-source copy**. The original private project and its backup are untouched.
本仓库为**脱敏开源版**，以下改动与路径对应关系在部署前务必阅读。

---

## 1. Upstream collector tools removed (license reason) / 上游采集工具已移除

- `pc-client/collector/tools/` originally contained 48 third-party WeChat / WeCom database decryption
  scripts. **All 48 files have been removed** from this repository.
- Upstream: `https://github.com/kenchikuliu/wechat-local-backup-search`
  ("WeChat Local Backup Search" / "WeChat 4.x Database Decryptor").
- That repository **declares no open-source license** (no LICENSE / SPDX / copyright notice) and has
  **no tags or releases**; its README only states "for learning and research on your own data".
  Therefore these files are NOT redistributed here.
- **Upstream version (commit-pinned)**: reference main-branch commit
  `53fbdd51ea036a170698cea751b8bcba7e311f5f` (2026-06-22). Pin to this commit or verify compatibility
  when fetching.
- **You must obtain them yourself and place them in `pc-client/collector/tools/`.**
  See `pc-client/collector/tools/PLACE_TOOLS_HERE.md` for the minimal file list:
  `find_wxwork_keys.py`, `key_scan_common.py`, `wxwork_crypto.py`,
  `decrypt_wxwork_db.py`, `key_utils.py`, `export_wxwork_messages.py`.
  Without them, `fetch_all.bat` / `client.py` / `collector/incremental_watch.py` will fail to find scripts.
- Required Python packages: `pycryptodome>=3.19,<4`, `zstandard>=0.22,<1`
  (upstream `requirements.txt` may also include optional `protobuf>=4.25,<6`).

---

## 2. Path & configuration changes / 路径与配置改动对照

| Item / 项目 | Open-source value / 开源版取值 | Note / 说明 |
|---|---|---|
| NAS URL (3 places) / 群晖地址 | `https://your-nas.example.com:60443` | `pc-client/config.json` → `server.base_url`; `android-client/android/app/src/main/assets/config.json` → `server.base_url`; `AppPrefs.kt` → `DEFAULT_SERVER_URL`. Must match `--dns` in your server certificate SAN. |
| DeepSeek API key (3 places) | `YOUR_DEEPSEEK_API_KEY` / `${DEEPSEEK_API_KEY}` | PC + Android: fill your own key; server: env var `DEEPSEEK_API_KEY`. |
| Client IDs / 客户端标识 | `pc-client`, `phone-client` | Renamed from identifiers containing a personal name. Updated in `pc-client/config.json`, Android `assets/config.json`, `AppPrefs.kt`, `server/tools/gen_certs.py`, `README.md`, `docs/USER_GUIDE_ZH.md`. Must match `server/config/clients.json`. |
| Identity rules (3 places) / 身份规则 | `Your Name`, `Your School`, `Class Teacher`, generic rules | `pc-client/config.json`, `server/config/server.json`, Android `assets/config.json` → `identity`. |
| WeCom DB dir / 企微数据库目录 | `auto` | `pc-client/config.json` → `collect.wxwork_db_dir`. |
| Keys / decrypted / export paths | `data/wxwork_keys.json`, `data/wxwork_decrypted`, `data/wxwork_export` | Relative to `pc-client/`. Generated at runtime; ignored by git. |
| Tools config auto-generation / 工具兼容配置 | `pc-client/collector/tools/config.json` | `pc-client/config.py:sync_tools_config()` generates it from root `config.json`, automatically prefixing relative paths with `../../`. The parent directory is auto-created if missing. |

---

## 3. Removed sensitive / runtime files / 已移除的敏感与运行文件

- All private keys `*.key`, keystores `*.p12`, certificates `*.crt`
- `pc-client/data/wxwork_keys.json`, `pc-client/data/wxwork_decrypted/*.db`
- Runtime databases `pc-client/state/client.db`, `server/data/todo.db`
- Certificate fingerprint allowlist `server/config/clients.json` (example: `clients.example.json`)
- All `*.log`, compiled APK `android-client/apk/*.apk`, Docker image `deploy/*.tar`
- `AI修改说明.md` (contained private deployment notes and a certificate password)

Empty directories keep `.gitkeep`; `.gitignore` prevents accidental commits of secrets.

---

## 4. First-time deployment / 首次部署步骤

1. Generate your own mTLS certificates:
   ```bash
   python server/tools/gen_certs.py --nas-ip <NAS_LAN_IP> --dns <YOUR_DOMAIN> --password "<STRONG_PASSWORD>" --force
   ```
   This creates `server/certs/`, `pc-client/certs/`, `android-client/certs/`, Android `assets/ca.crt`
   + `phone-client.p12`, and registers fingerprints in `server/config/clients.json`.
2. Set your DeepSeek API key and NAS URL in the three config files listed in section 2.
3. Place the upstream collector scripts in `pc-client/collector/tools/` (section 1).
4. Build Android APK from an ASCII-only path with JDK 17 + Android SDK 34; on first launch enter
   the P12 password you chose in step 1 (stored on device only).
5. See `docs/USER_GUIDE_ZH.md` for full deployment, sync rules, and verification steps.

---

## 5. Required versions & deployment environment / 工具版本与部署环境

### Server (Synology Docker) / 服务端
| Item | Requirement |
|---|---|
| Docker | Synology Container Manager (DSM 7.x) or Docker Compose v2; open **TCP 60443** |
| Runtime image | `python:3.12-slim` (standard library only, no pip packages) |
| Architecture | amd64 (x86_64) or arm64, matching the pulled image |
| Volume | `/volume1/docker/wecom-todo/server:/app` (adjust if not volume1) |
| Certificates | `openssl` (auto-detected by `gen_certs.py`, incl. Git/PortableGit bundled openssl; must support `PBE-SHA1-3DES` + `sha1` MAC, OpenSSL 1.1.1 / 3.x) |
| Secret | env var `DEEPSEEK_API_KEY` recommended |

### PC client (Windows) / 电脑端
| Item | Requirement |
|---|---|
| OS | Windows 10 / 11, Administrator privileges (reads WeCom process memory & local DB); WeCom desktop logged in |
| Python | **3.12+** (checked by `fetch_all.bat`, Add Python to PATH) |
| Python packages | `pycryptodome>=3.19,<4`, `zstandard>=0.22,<1` |
| Upstream tools | self-obtained into `pc-client/collector/tools/` (see `PLACE_TOOLS_HERE.md`) |
| TLS | 1.2+ mTLS, PEM cert `ca.crt` + `pc-client.crt/key` (no password) |

### Android client / 手机端
| Item | Requirement |
|---|---|
| Android | **8.0+** (minSdk 26, targetSdk 34, compileSdk 34) |
| JDK / Gradle | **JDK 17** / **Gradle 8.7** |
| AGP / Kotlin | **8.5.2** / **1.9.24** (`jvmTarget = 17`) |
| Libraries | `androidx.core:core-ktx:1.13.1`, `androidx.appcompat:appcompat:1.7.0` |
| Build path | **ASCII-only path** (Chinese path breaks Kotlin compilation) |
| Build command | `gradle assembleDebug --offline` (online once to resolve dependencies) |
| Permissions | Accessibility, Notification access, Battery optimization exemption, notification details; optional Calendar RW |
| Certificates | `assets/ca.crt` + `assets/phone-client.p12` generated by `gen_certs.py`; P12 password entered on first launch |

### Common / 公共
- DeepSeek API account with balance (`https://api.deepseek.com/v1`, model `deepseek-chat`)
- TLS 1.2+ mTLS, P12 exported with `PBE-SHA1-3DES` + `sha1` MAC (Windows + Android KeyStore compatible)
- Outbound: TCP 60443 (NAS) and HTTPS 443 (DeepSeek)

See `docs/USER_GUIDE_ZH.md` section「前置：环境与版本要求」for the Chinese version of these tables.
