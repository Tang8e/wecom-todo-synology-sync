# WeCom Todo · Synology Sync

中文 ｜ [English](README_EN.md)

[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Android](https://img.shields.io/badge/Android-8.0%2B-3DDC84?logo=android&logoColor=white)](https://developer.android.com/)
[![JDK](https://img.shields.io/badge/JDK-17-ED8B00?logo=openjdk&logoColor=white)](https://adoptium.net/)
[![Gradle](https://img.shields.io/badge/Gradle-8.7-02303A?logo=gradle&logoColor=white)](https://gradle.org/)
[![TLS](https://img.shields.io/badge/mTLS-TLS%201.2%2B-059669)](https://en.wikipedia.org/wiki/Mutual_authentication)
[![SQLite](https://img.shields.io/badge/SQLite-Relational-003B57?logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![DeepSeek](https://img.shields.io/badge/DeepSeek-deepseek--chat-4D6BFE)](https://api.deepseek.com/)

> A three-tier (PC / Android / Synology Docker) WeCom todo collaboration system: read-only local chat capture, DeepSeek-powered todo extraction, mTLS-encrypted sync, SSE real-time updates, and SQLite relational storage on every tier.

---

## ✨ Features

- Three tabs: **Pending / Done / Deleted**, reversible check & restore, sorted by due time then capture time
- Edit todo text & completion time (date/time picker); completion time shown as a separate light-blue tag above the text
- `mk1` / `mc1` local markers, `@所有人` stripped anywhere, near-duplicate messages collapsed
- Online: server-side DeepSeek triage · Offline: local DeepSeek triage + auto backfill
- Online mode + local-mode DeepSeek already-sent ledger, no duplicate calls on reconnect
- Base date (YYYY-MM-DD) chosen on first run; content before it is never synced
- SSE instant sync + heartbeat + zombie cleanup + daily backup + bounded retention
- New-todo alerts: PC flash + sound + hover-to-clear; Android persistent summary or one notification per todo (sorted); cross-client seen state
- Android long-press menu (Edit / Calendar / Delete), system calendar sync, local-key balance display
- Android three-page swipe loop (Pending / Done / Deleted) with pinned status row & tabs, lightweight translate/alpha animation
- Notification display switch (summary vs one notification per todo) and checkbox-only / optional triple-tap check
- Three-tier `state_changed_at` arbitration + `POST /api/todos/sync` full-state merge; base-date filtered display & stale-todo cleanup
- Self-sent messages excluded (right-side bubble + notification sender), sender backfill, `[a11y]` / `[alive]` capture & keep-alive diagnostics
- All three tiers use relational SQLite (no JSON text columns), WAL + cross-process locking
- PC floating window: click `-` to collapse, click status to sync (`✓` feedback); collapse/expand keeps exact position without drifting; startup/stop scripts auto-exit on success; no built-in sample data
- mTLS 1.2+, certificate SAN verification, SHA-256 fingerprint allowlist, rate limiting

---

## 🖼️ Visuals

### System Architecture

![System Architecture](docs/images/en/architecture.svg)

### Sync Flow

![Sync Flow](docs/images/en/dataflow.svg)

### Relational SQLite Schema

![Relational SQLite Schema](docs/images/en/schema.svg)

### UI Overview (sample data, no real todos)

![UI Overview](docs/images/en/ui-overview.svg)

### 📸 Real Screenshots

**PC — Floating Window (three tabs + Synology status) and collapsed To-do tab**

<table>
  <tr>
    <td width="62%" valign="middle"><img src="assets/pc-floating-main.png" alt="PC Floating Window (three tabs + Synology status)" width="100%"/></td>
    <td width="38%" valign="middle"><img src="assets/pc-floating-tab.png" alt="Collapsed To-do tab" width="100%"/></td>
  </tr>
</table>

**PC — Collect & Sync Log**

![PC Startup Log](docs/images/screenshots/pc-startup-log.png)

**Android — My Day**

![Android Home](assets/image-20261230-192404-534fc3d2.jpg)

---

## 🚀 Quick Start

### 1. Generate mTLS certificates

```bash
python server/tools/gen_certs.py --nas-ip <NAS_LAN_IP> --dns <YOUR_DOMAIN> --password "<STRONG_PASSWORD>" --force
```

Windows users can double-click `tools\一键生成证书.bat`.

### 2. Configure

Set your own DeepSeek API key and NAS URL in:

- `pc-client/config.json` → `api.api_key`, `server.base_url`
- `android-client/android/app/src/main/assets/config.json` → `deepseek.api_key`, `server.base_url`
- Server: environment variable `DEEPSEEK_API_KEY`

### 3. Deploy server

```bash
cd /volume1/docker/wecom-todo
docker compose up -d
```

Open **TCP 60443** on the NAS.

### 4. Run clients

- **PC**: double-click `pc-client\fetch_all.bat` (first run asks for base date; place upstream collector scripts in `pc-client/collector/tools/` first — see [`PLACE_TOOLS_HERE.md`](pc-client/collector/tools/PLACE_TOOLS_HERE.md)).
- **Android**: copy `android-client/android/` to an **ASCII-only path**, run `gradle assembleDebug`, install the APK, and enter the P12 certificate password on first launch.

---

## 🧩 Requirements

| Tier | Requirements |
|---|---|
| Server | Synology Container Manager (DSM 7.x) / Docker Compose v2, `python:3.12-slim`, TCP 60443 |
| PC | Windows 10/11 + Administrator, Python 3.12+, `pycryptodome>=3.19,<4`, `zstandard>=0.22,<1`, WeCom desktop logged in |
| Android | Android 8.0+ (minSdk 26 / targetSdk 34), JDK 17, Gradle 8.7, AGP 8.5.2, Kotlin 1.9.24, ASCII-only build path |
| Common | DeepSeek API key (`deepseek-chat`), TLS 1.2+, `openssl` with `PBE-SHA1-3DES` + `sha1` MAC |

Full version tables: [`OPENSOURCE.md`](OPENSOURCE.md) §5 · [Chinese deployment guide](docs/USER_GUIDE_ZH.md)

---

## 💛 Follow & Support

Follow the author's WeChat Official Account for project updates, or sponsor this project if it helped you (completely voluntary).

| WeChat Official Account | Sponsor |
|---|---|
| ![关注公众号](docs/images/qr_wechat_official.png) | ![赞赏支持](docs/images/qr_donate.png) |

> Author: 躺师傅学会了摸爬滚打 · Source: [github.com/Tang8e/wecom-todo-synology-sync](https://github.com/Tang8e/wecom-todo-synology-sync)

---

## 📁 Documentation

- [Changelog](CHANGELOG.md) — Resolved issues, root causes & fixes
- [中文完整部署与验收手册](docs/USER_GUIDE_ZH.md) — Full Chinese deployment, API, sync rules & troubleshooting guide
- [Open-Source Notes](OPENSOURCE.md) — Sanitization details, path mapping, upstream tool removal, versions
- [Upstream Collector Tools](pc-client/collector/tools/PLACE_TOOLS_HERE.md) — Minimal file list & compatibility config
- [Diagram Generator](docs/generate_images.py) — Regenerate architecture / flow / schema SVGs from project source
- [Screenshot Redactor](docs/process_screenshots.py) — Crop & redact real screenshots for publication

---

## 📜 License

This project is licensed under the **Apache License 2.0** (see [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE)). You may use, modify, and distribute it commercially or privately, provided you retain the copyright, license text, `NOTICE`, and a clear notice of changes. An express patent grant is included; no warranty is provided. The license covers only original code distributed in this repository — upstream collector/decryption tools are **not** redistributed and remain subject to their own terms.

> Author: 躺师傅学会了摸爬滚打 · The Android app's "About" page also states this license with the repository URL.

---

## 🔒 Open-Source Notice

This repository is a sanitized release: **no** private keys, certificates, API keys, WeCom database keys, decrypted chat databases, runtime SQLite databases, logs, compiled APKs, Docker images, or personal data. Screenshots voluntarily provided by the author in this README are excluded from that guarantee and may contain real interface text. Upstream collector scripts (which declare no open-source license) are **not redistributed**; obtain them yourself per [`PLACE_TOOLS_HERE.md`](pc-client/collector/tools/PLACE_TOOLS_HERE.md). Distributed under Apache-2.0; derivative works must retain [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE) and state modifications.

---

## ⚠️ Disclaimer

For personal, authorized access to your own local data only. Do not use for unauthorized data access. The upstream decryption tools are provided by a third party without an explicit open-source license; evaluate compliance before use.
