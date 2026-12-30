#!/usr/bin/env python3
"""从项目真实配置/代码生成开源说明用 SVG 示意图（不含任何真实业务数据）。

用法: python docs/generate_images.py
输出: docs/images/zh/*.svg（中文）与 docs/images/en/*.svg（英文）
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / "docs" / "images"

# 从项目读取真实参数
ver = re.search(r'versionName\s+"([^"]+)"', (ROOT / "android-client/android/app/build.gradle").read_text(encoding="utf-8")).group(1)
srv = json.loads((ROOT / "server/config/server.json").read_text(encoding="utf-8"))
PORT = srv["tls"]["port"]
TLS = srv["tls"]["min_version"]
MODEL = srv["deepseek"]["model"]

def tables(path, pattern):
    s = (ROOT / path).read_text(encoding="utf-8")
    return sorted(set(re.findall(pattern, s)))

T_SERVER = tables("server/core/db.py", r'CREATE TABLE IF NOT EXISTS (\w+)')
T_PC = tables("pc-client/pc_db.py", r'CREATE TABLE IF NOT EXISTS (\w+)')
T_ANDROID = tables("android-client/android/app/src/main/java/com/example/wecomcapture/LocalDb.kt", r'CREATE TABLE IF NOT EXISTS (\w+)')

C = dict(bg="#ffffff", ink="#1f2937", muted="#6b7280", blue="#2563eb", cyan="#0891b2",
         green="#059669", amber="#d97706", purple="#7c3aed", red="#dc2626",
         line="#cbd5e1", card="#f8fafc", border="#e2e8f0", bluebg="#eff6ff",
         greenbg="#ecfdf5", amberbg="#fffbeb", purplebg="#f5f3ff")

T = {
    "zh": {
        "arch_title": "系统架构",
        "arch_sub": f"mTLS {TLS} · 端口 {PORT} · 三端全部 SQLite · SSE 即时同步",
        "pc": "电脑端 (Windows)",
        "pc_lines": ["只读企业微信本地数据库", "增量解密 + SQL 入队", "Tkinter 待办浮窗",
                     "SQLite: " + ", ".join(T_PC[:4]) + " ...", "PEM 证书（无口令）"],
        "android": "手机端",
        "android_lines": ["通知监听 + 无障碍采集", "三页切换 / 长按菜单", "日历同步 + 本地 Key 查余额",
                          "SQLite: " + ", ".join(T_ANDROID[:4]) + " ...", "P12 证书（口令仅存本机）"],
        "server": "群晖服务端",
        "server_lines": ["Docker python:3.12-slim", f"mTLS HTTPS :{PORT} + SSE", "DeepSeek 整理 + 标记校验",
                         "SQLite: " + ", ".join(T_SERVER[:4]) + " ...", "指纹白名单 + 每日备份"],
        "deepseek": "DeepSeek API",
        "deepseek_lines": [f"模型：{MODEL}", "对话 → 提炼待办", "自动完成时间 / 余额"],
        "arch_note1": "核心标记：三端本地计算 mk1（记录）+ mc1（正文），任意位置去除 @所有人",
        "arch_note2": "全部状态（完成 / 编辑 / 删除 / 已查看）经 done_overrides + SSE 事件同步，与游标无关",
        "flow_title": "同步流程",
        "flow_sub": "方案 a（在线）先上报再全量拉取；方案 b（离线）本机整理后联网补传",
        "flow1": "1. 采集",
        "flow1_lines": ["企微数据库或系统通知", "本地计算 mk1 / mc1"],
        "flow2": "2. 上报",
        "flow2_lines": ["POST /api/messages", "POST /api/todos/update"],
        "flow3": "3. 服务端整理",
        "flow3_lines": ["DeepSeek + 标记校验", "todos + done_overrides"],
        "flow4": "4. 全量拉取",
        "flow4_lines": ["GET /api/sync?since_seq=0", "合并并应用覆盖账本"],
        "planb": "方案 b — 离线兜底",
        "planb_lines": "连不上服务端 → 本机 DeepSeek 整理 → 变更暂存 done_changes / outbox → 恢复后自动补传",
        "sse": "实时 SSE",
        "sse_lines": ["GET /api/events?since_seq=N · 25 秒心跳 · 60 秒 /api/health 续命 · 150 秒僵尸清理",
                      "任何变更广播 seq → 两端同步 → seen_seq 清除两端新待办提示"],
        "schema_title": "三端关系化表结构",
        "schema_sub": "无 JSON 文本列 · WAL 模式 · 跨进程锁",
        "server_col": "服务端",
        "pc_col": "电脑端",
        "android_col": "手机端",
        "tables_count": "{n} 张表",
        "ui_title": "界面示意（示例数据，非真实待办）",
        "ui_sub": "两端均为三页 · 手机端长按菜单 · 完成时间独立为上方小标签",
        "pc_window": "电脑端浮窗 · ● 群晖在线",
        "tabs_pc": "待办 (2)   已完成 (1)   已删除 (1)",
        "ui_items": ["☐  2026-12-28 09:00  提交示例材料", "☐  2026-12-29 17:00  检查示例设备",
                     "☑  示例通知已登记", "☐  示例撤销项（已删除页可恢复）"],
        "ui_sort": "排序：完成时间降序，采集时间兜底 · +N 新待办提示 / 悬停清除",
        "my_day": "我的一天",
        "version_online": f"v{ver} · ● 群晖在线",
        "tabs_phone": "待办(2) 已完成(1) 已删除(1)",
        "phone_items": ["☐ 09:00 示例材料", "☐ 17:00 示例设备", "☑ 示例登记"],
        "long_press": "长按菜单",
        "long_press_lines": ["编辑  ·  日历  ·  删除", "（已删除页：恢复）"],
        "key_features": "功能要点",
        "key_features_lines": ["• 三页待办视图", "• 可逆完成与删除", "• DeepSeek 整理",
                               "• SSE 即时同步", "• mTLS + P12", "• 基准日过滤"],
        "discipline": "数据纪律",
        "discipline_lines": ["• 无真实聊天数据", "• 无密钥 / 证书", "• SQLite 关系化",
                             "• 本地 Key 查余额", "• 日历同步", "• 每日自动备份"],
    },
    "en": {
        "arch_title": "System Architecture",
        "arch_sub": f"mTLS {TLS} · Port {PORT} · SQLite on all 3 tiers · SSE real-time sync",
        "pc": "PC Client (Windows)",
        "pc_lines": ["WeCom local DB read-only", "Incremental decrypt + SQL inbox",
                     "Floating todo window (Tkinter)",
                     "SQLite: " + ", ".join(T_PC[:4]) + " ...", "PEM cert (no password)"],
        "android": "Android Client",
        "android_lines": ["Notification + Accessibility", "3 tabs / long-press menu",
                          "Calendar sync + local balance",
                          "SQLite: " + ", ".join(T_ANDROID[:4]) + " ...", "P12 cert (password on device)"],
        "server": "Synology Server",
        "server_lines": ["Docker python:3.12-slim", f"mTLS HTTPS :{PORT} + SSE",
                         "DeepSeek triage + mark verify",
                         "SQLite: " + ", ".join(T_SERVER[:4]) + " ...", "Fingerprint allowlist + daily backup"],
        "deepseek": "DeepSeek API",
        "deepseek_lines": [f"Model: {MODEL}", "Chat → todo extraction", "Auto due_time / balance"],
        "arch_note1": "Core markers: mk1 (record) + mc1 (content) computed locally on 3 tiers · @all mentions stripped anywhere",
        "arch_note2": "All state (done / edited / deleted / seen) synchronized via done_overrides + SSE events, cursor-independent",
        "flow_title": "Sync Flow",
        "flow_sub": "Plan A (online) uploads first then pulls full; Plan B (offline) triages locally and backfills later",
        "flow1": "1. Collect",
        "flow1_lines": ["WeCom DB or notifications", "Compute mk1 / mc1 locally"],
        "flow2": "2. Upload",
        "flow2_lines": ["POST /api/messages", "POST /api/todos/update"],
        "flow3": "3. Server Triage",
        "flow3_lines": ["DeepSeek + mark verify", "todos + done_overrides"],
        "flow4": "4. Full Pull",
        "flow4_lines": ["GET /api/sync?since_seq=0", "Merge & apply overrides"],
        "planb": "Plan B — Offline fallback",
        "planb_lines": "Server unreachable → local DeepSeek triage → changes queued in done_changes / outbox → auto-uploaded on reconnect",
        "sse": "Real-time SSE",
        "sse_lines": ["GET /api/events?since_seq=N · 25s ping heartbeat · 60s /api/health keepalive · 150s zombie cleanup",
                      "Any change broadcasts seq → both clients sync → seen_seq clears new-todo alerts on both ends"],
        "schema_title": "Relational SQLite Schema",
        "schema_sub": "No JSON text columns · WAL mode · cross-process locking",
        "server_col": "Server",
        "pc_col": "PC Client",
        "android_col": "Android",
        "tables_count": "{n} tables",
        "ui_title": "UI Overview (sample data, no real todos)",
        "ui_sub": "Three tabs on both clients · long-press menu on Android · completion time as a separate tag",
        "pc_window": "PC Floating Window · ● Synology Online",
        "tabs_pc": "Pending (2)    Done (1)    Deleted (1)",
        "ui_items": ["☐  2026-12-28 09:00  Submit sample form", "☐  2026-12-29 17:00  Check sample device",
                     "☑  Sample notice recorded", "☐  Sample reverted item (restorable on Deleted tab)"],
        "ui_sort": "Sort: due_time DESC, then capture time DESC · +N new alert / hover to clear",
        "my_day": "My Day",
        "version_online": f"v{ver} · ● Synology Online",
        "tabs_phone": "Pending(2) Done(1) Deleted(1)",
        "phone_items": ["☐ 09:00 Sample form", "☐ 17:00 Sample device", "☑ Sample record"],
        "long_press": "Long-press menu",
        "long_press_lines": ["Edit  ·  Calendar  ·  Delete", "(Deleted tab: Restore)"],
        "key_features": "Key Features",
        "key_features_lines": ["• 3-tab todo views", "• Reversible check & delete", "• DeepSeek triage",
                               "• SSE instant sync", "• mTLS + P12", "• Base-date filter"],
        "discipline": "Data Discipline",
        "discipline_lines": ["• No real chat data", "• No keys / certs", "• SQLite relational",
                             "• Local key balance", "• Calendar sync", "• Daily backup"],
    },
}

def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

def svg(w, h, body, title):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
            f'role="img" aria-label="{esc(title)}">\n'
            f'<title>{esc(title)}</title>\n'
            f'<rect width="{w}" height="{h}" fill="{C["bg"]}"/>\n'
            '<style>'
            '.t{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Noto Sans SC","Microsoft YaHei",sans-serif}'
            '.h{font-size:20px;font-weight:700;fill:'+C['ink']+'}'
            '.sub{font-size:12px;fill:'+C['muted']+'}'
            '.ct{font-size:14px;font-weight:700;fill:'+C['ink']+'}'
            '.cb{font-size:11.5px;fill:'+C['muted']+'}'
            '.lbl{font-size:11px;font-weight:600;fill:'+C['ink']+'}'
            '</style>\n' + body + '\n</svg>\n')

def box(x, y, w, h, title, lines, accent, fill=None, radius=10):
    fill = fill or C["card"]
    out = [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{fill}" stroke="{accent}" stroke-width="1.5"/>',
           f'<rect x="{x}" y="{y}" width="{w}" height="5" rx="2" fill="{accent}"/>',
           f'<text class="t ct" x="{x+14}" y="{y+28}">{esc(title)}</text>']
    for i, ln in enumerate(lines):
        out.append(f'<text class="t cb" x="{x+14}" y="{y+48+i*17}">{esc(ln)}</text>')
    return "\n".join(out)

def arrow(x1, y1, x2, y2, label="", color=None, dash=False, label_dy=0):
    color = color or C["line"]
    d = ' stroke-dasharray="5 4"' if dash else ''
    midx, midy = (x1 + x2) / 2, (y1 + y2) / 2
    out = [f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="2"{d} marker-end="url(#ar)"/>']
    if label:
        lw = max(76, min(150, len(label) * 6.4 + 22))
        ly = midy + label_dy
        out.append(f'<rect x="{midx-lw/2:.1f}" y="{ly-11}" width="{lw:.1f}" height="20" rx="10" fill="#ffffff" stroke="{color}" stroke-width="1"/>')
        out.append(f'<text class="t" text-anchor="middle" x="{midx}" y="{ly+3}" font-size="10.5" font-weight="600" fill="{color}">{esc(label)}</text>')
    return "\n".join(out)

def defs():
    return ('<defs><marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
            'orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="' + C['muted'] + '"/></marker></defs>')

def generate(lang):
    L = T[lang]
    OUT = BASE / lang
    OUT.mkdir(parents=True, exist_ok=True)

    # 1) 架构图：左右分区 + 平行不交叉箭头，标签放在间隙内不压框内文字
    w, h = 1120, 480
    pc_lines = list(L["pc_lines"])
    android_lines = list(L["android_lines"])
    server_lines = list(L["server_lines"])
    pc_lines[3] = "SQLite: " + L["tables_count"].format(n=len(T_PC))
    android_lines[3] = "SQLite: " + L["tables_count"].format(n=len(T_ANDROID))
    server_lines[3] = "SQLite: " + L["tables_count"].format(n=len(T_SERVER))
    b = [defs(),
         f'<text class="t h" x="28" y="38">{esc(L["arch_title"])}</text>',
         f'<text class="t sub" x="28" y="58">{esc(L["arch_sub"])}</text>',
         box(28, 80, 250, 140, L["pc"], pc_lines, C["blue"], C["bluebg"]),
         box(28, 250, 250, 140, L["android"], android_lines, C["green"], C["greenbg"]),
         box(440, 110, 280, 230, L["server"], server_lines, C["purple"], C["purplebg"]),
         box(830, 150, 250, 115, L["deepseek"], L["deepseek_lines"], C["amber"], C["amberbg"]),
         # 上组：PC ↔ 服务端，两条平行线，标签上下错开
         arrow(278, 135, 440, 135, "POST /api/*", C["blue"], label_dy=-14),
         arrow(440, 195, 278, 195, "GET /api/sync + SSE", C["green"], label_dy=14),
         # 下组：手机端 ↔ 服务端，两条平行线，标签上下错开
         arrow(278, 275, 440, 275, "POST /api/*", C["green"], label_dy=-14),
         arrow(440, 325, 278, 325, "GET /api/sync + SSE", C["blue"], label_dy=14),
         # 服务端 → DeepSeek
         arrow(720, 200, 830, 200, "HTTPS 443", C["amber"], label_dy=-14),
         f'<rect x="28" y="410" width="1064" height="50" rx="8" fill="{C["card"]}" stroke="{C["border"]}"/>',
         f'<text class="t cb" x="44" y="430">{esc(L["arch_note1"])}</text>',
         f'<text class="t cb" x="44" y="448">{esc(L["arch_note2"])}</text>']
    (OUT / "architecture.svg").write_text(svg(w, h, "\n".join(b), L["arch_title"]), encoding="utf-8")

    # 2) 数据流图（在线/离线双方案）
    w, h = 960, 400
    b = [defs(),
         f'<text class="t h" x="28" y="38">{esc(L["flow_title"])}</text>',
         f'<text class="t sub" x="28" y="58">{esc(L["flow_sub"])}</text>',
         box(28, 88, 200, 90, L["flow1"], L["flow1_lines"], C["cyan"]),
         box(268, 88, 200, 90, L["flow2"], L["flow2_lines"], C["blue"]),
         box(508, 88, 200, 90, L["flow3"], L["flow3_lines"], C["purple"]),
         box(748, 88, 184, 90, L["flow4"], L["flow4_lines"], C["green"]),
         arrow(228, 133, 268, 133), arrow(468, 133, 508, 133), arrow(708, 133, 748, 133),
         f'<rect x="28" y="212" width="904" height="64" rx="10" fill="{C["amberbg"]}" stroke="{C["amber"]}" stroke-width="1.3"/>',
         f'<text class="t ct" x="46" y="238">{esc(L["planb"])}</text>',
         f'<text class="t cb" x="46" y="260">{esc(L["planb_lines"])}</text>',
         f'<rect x="28" y="296" width="904" height="78" rx="10" fill="{C["greenbg"]}" stroke="{C["green"]}" stroke-width="1.3"/>',
         f'<text class="t ct" x="46" y="322">{esc(L["sse"])}</text>',
         f'<text class="t cb" x="46" y="344">{esc(L["sse_lines"][0])}</text>',
         f'<text class="t cb" x="46" y="362">{esc(L["sse_lines"][1])}</text>']
    (OUT / "dataflow.svg").write_text(svg(w, h, "\n".join(b), L["flow_title"]), encoding="utf-8")

    # 3) SQLite 三端关系表
    w, h = 960, 330
    cols = [(28, L["server_col"], T_SERVER, C["purple"]),
            (348, L["pc_col"], T_PC, C["blue"]),
            (668, L["android_col"], T_ANDROID, C["green"])]
    b = [defs(),
         f'<text class="t h" x="28" y="38">{esc(L["schema_title"])}</text>',
         f'<text class="t sub" x="28" y="58">{esc(L["schema_sub"])}</text>']
    for x, title, ts, ac in cols:
        b.append(f'<rect x="{x}" y="80" width="264" height="228" rx="10" fill="{C["card"]}" stroke="{ac}" stroke-width="1.5"/>')
        b.append(f'<rect x="{x}" y="80" width="264" height="5" rx="2" fill="{ac}"/>')
        b.append(f'<text class="t ct" x="{x+14}" y="108">{esc(title)}</text>')
        b.append(f'<text class="t cb" x="{x+14}" y="128">{esc(L["tables_count"].format(n=len(ts)))}</text>')
        for i, t in enumerate(ts):
            b.append(f'<rect x="{x+14}" y="{140+i*19}" width="236" height="16" rx="4" fill="{C["bg"]}" stroke="{C["border"]}"/>')
            b.append(f'<text class="t" x="{x+22}" y="{152+i*19}" font-size="11" fill="{ac}">{esc(t)}</text>')
    (OUT / "schema.svg").write_text(svg(w, h, "\n".join(b), L["schema_title"]), encoding="utf-8")

    # 4) UI 示意图（虚构示例文案，无任何真实数据）
    w, h = 960, 430
    b = [defs(),
         f'<text class="t h" x="28" y="38">{esc(L["ui_title"])}</text>',
         f'<text class="t sub" x="28" y="58">{esc(L["ui_sub"])}</text>',
         f'<rect x="28" y="80" width="440" height="320" rx="12" fill="{C["bg"]}" stroke="{C["blue"]}" stroke-width="2"/>',
         f'<rect x="28" y="80" width="440" height="36" rx="12" fill="{C["bluebg"]}"/>',
         f'<text class="t lbl" x="44" y="103">{esc(L["pc_window"])}</text>',
         f'<rect x="44" y="126" width="408" height="28" rx="6" fill="{C["bluebg"]}"/>',
         f'<text class="t lbl" x="56" y="145">{esc(L["tabs_pc"])}</text>']
    for i, it in enumerate(L["ui_items"]):
        y = 166 + i * 44
        b.append(f'<rect x="44" y="{y}" width="408" height="36" rx="6" fill="{C["card"]}" stroke="{C["border"]}"/>')
        b.append(f'<text class="t" x="56" y="{y+23}" font-size="12" fill="{C["ink"]}">{esc(it)}</text>')
    b.append(f'<text class="t cb" x="44" y="382">{esc(L["ui_sort"])}</text>')
    b += [f'<rect x="520" y="80" width="196" height="320" rx="18" fill="{C["bg"]}" stroke="{C["ink"]}" stroke-width="2"/>',
          f'<rect x="558" y="88" width="120" height="7" rx="3" fill="{C["border"]}"/>',
          f'<text class="t lbl" x="536" y="118">{esc(L["my_day"])}</text>',
          f'<text class="t cb" x="536" y="136">{esc(L["version_online"])}</text>',
          f'<rect x="534" y="148" width="168" height="26" rx="6" fill="{C["bluebg"]}"/>',
          f'<text class="t" x="542" y="166" font-size="10.5" fill="{C["blue"]}">{esc(L["tabs_phone"])}</text>']
    for i, it in enumerate(L["phone_items"]):
        y = 184 + i * 38
        b.append(f'<rect x="534" y="{y}" width="168" height="30" rx="6" fill="{C["card"]}" stroke="{C["border"]}"/>')
        b.append(f'<text class="t" x="542" y="{y+19}" font-size="10.5" fill="{C["ink"]}">{esc(it)}</text>')
    b += [f'<rect x="550" y="310" width="136" height="62" rx="8" fill="{C["amberbg"]}" stroke="{C["amber"]}" stroke-width="1.5"/>',
          f'<text class="t lbl" x="562" y="330">{esc(L["long_press"])}</text>',
          f'<text class="t cb" x="562" y="348">{esc(L["long_press_lines"][0])}</text>',
          f'<text class="t cb" x="562" y="363">{esc(L["long_press_lines"][1])}</text>',
          f'<rect x="738" y="80" width="194" height="150" rx="10" fill="{C["card"]}" stroke="{C["border"]}"/>',
          f'<text class="t ct" x="752" y="106">{esc(L["key_features"])}</text>']
    for i, ln in enumerate(L["key_features_lines"]):
        b.append(f'<text class="t cb" x="752" y="{130+i*17}">{esc(ln)}</text>')
    b += [f'<rect x="738" y="246" width="194" height="154" rx="10" fill="{C["card"]}" stroke="{C["border"]}"/>',
          f'<text class="t ct" x="752" y="272">{esc(L["discipline"])}</text>']
    for i, ln in enumerate(L["discipline_lines"]):
        b.append(f'<text class="t cb" x="752" y="{296+i*17}">{esc(ln)}</text>')
    (OUT / "ui-overview.svg").write_text(svg(w, h, "\n".join(b), L["ui_title"]), encoding="utf-8")

for lang in ("zh", "en"):
    generate(lang)
print("generated:", ", ".join(str(p.relative_to(ROOT)) for p in sorted(BASE.rglob("*.svg"))))
