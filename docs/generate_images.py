#!/usr/bin/env python3
"""从项目真实配置/代码生成开源说明用 SVG 示意图（不含任何真实业务数据）。

用法: python docs/generate_images.py
输出: docs/images/*.svg
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "images"
OUT.mkdir(parents=True, exist_ok=True)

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
            '.tag{font-size:10px;font-weight:700;fill:#fff}'
            '</style>\n' + body + '\n</svg>\n')

def box(x, y, w, h, title, lines, accent, fill=None, radius=10):
    fill = fill or C["card"]
    out = [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{fill}" stroke="{accent}" stroke-width="1.5"/>',
           f'<rect x="{x}" y="{y}" width="{w}" height="5" rx="2" fill="{accent}"/>',
           f'<text class="t ct" x="{x+14}" y="{y+28}">{esc(title)}</text>']
    for i, ln in enumerate(lines):
        out.append(f'<text class="t cb" x="{x+14}" y="{y+48+i*17}">{esc(ln)}</text>')
    return "\n".join(out)

def arrow(x1, y1, x2, y2, label="", color=None, dash=False):
    color = color or C["line"]
    d = ' stroke-dasharray="5 4"' if dash else ''
    midx, midy = (x1 + x2) / 2, (y1 + y2) / 2
    out = [f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="2"{d} marker-end="url(#ar)"/>']
    if label:
        out.append(f'<rect x="{midx-58}" y="{midy-12}" width="116" height="20" rx="10" fill="#ffffff" stroke="{color}" stroke-width="1"/>')
        out.append(f'<text class="t" text-anchor="middle" x="{midx}" y="{midy+2}" font-size="10.5" font-weight="600" fill="{color}">{esc(label)}</text>')
    return "\n".join(out)

def defs():
    return ('<defs><marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
            'orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="' + C['muted'] + '"/></marker></defs>')

# 1) 架构图
w, h = 960, 470
b = [defs(),
     f'<text class="t h" x="28" y="38">System Architecture / 系统架构</text>',
     f'<text class="t sub" x="28" y="58">mTLS {TLS} · Port {PORT} · SQLite on all 3 tiers · SSE real-time sync</text>',
     box(28, 80, 240, 128, "PC Client / 电脑端 (Windows)",
         ["WeCom local DB read-only", "Incremental decrypt + SQL inbox", "Floating todo window (Tkinter)",
          "SQLite: " + ", ".join(T_PC[:4]) + " ...", "PEM cert (no password)"], C["blue"], C["bluebg"]),
     box(28, 240, 240, 128, "Android Client / 手机端",
         ["Notification + Accessibility", "3 tabs / long-press menu", "Calendar sync + local balance",
          "SQLite: " + ", ".join(T_ANDROID[:4]) + " ...", "P12 cert (password on device)"], C["green"], C["greenbg"]),
     box(360, 150, 260, 150, "Synology Server / 群晖服务端",
         ["Docker python:3.12-slim", f"mTLS HTTPS :{PORT} + SSE", "DeepSeek triage + mark verify",
          "SQLite: " + ", ".join(T_SERVER[:4]) + " ...", "Fingerprint allowlist + daily backup"], C["purple"], C["purplebg"]),
     box(700, 150, 230, 105, "DeepSeek API",
         [f"Model: {MODEL}", "Chat → todo extraction", "Auto due_time / balance"], C["amber"], C["amberbg"]),
     arrow(268, 144, 360, 200, "POST /api/*", C["blue"]),
     arrow(360, 235, 268, 290, "GET /api/sync + SSE", C["green"]),
     arrow(268, 304, 360, 260, "POST /api/*", C["green"]),
     arrow(360, 195, 268, 160, "GET /api/sync + SSE", C["blue"]),
     arrow(620, 200, 700, 200, "HTTPS 443", C["amber"]),
     f'<rect x="28" y="398" width="902" height="48" rx="8" fill="{C["card"]}" stroke="{C["border"]}"/>',
     f'<text class="t cb" x="44" y="418">Core markers / 核心标记：mk1 (record) + mc1 (content) computed locally on 3 tiers · @所有人 stripped anywhere</text>',
     f'<text class="t cb" x="44" y="436">All state (done / edited / deleted / seen) synchronized via done_overrides + SSE events, cursor-independent</text>']
(OUT / "architecture.svg").write_text(svg(w, h, "\n".join(b), "System Architecture"), encoding="utf-8")

# 2) 数据流图（在线/离线双方案）
w, h = 960, 400
b = [defs(),
     f'<text class="t h" x="28" y="38">Sync Flow / 同步流程</text>',
     f'<text class="t sub" x="28" y="58">Plan A (online) uploads first then pulls full; Plan B (offline) triages locally and backfills later</text>',
     box(28, 88, 200, 90, "1. Collect / 采集", ["WeCom DB or notifications", "Compute mk1 / mc1 locally"], C["cyan"]),
     box(268, 88, 200, 90, "2. Upload / 上报", ["POST /api/messages", "POST /api/todos/update"], C["blue"]),
     box(508, 88, 200, 90, "3. Server Triage", ["DeepSeek + mark verify", "todos + done_overrides"], C["purple"]),
     box(748, 88, 184, 90, "4. Full Pull / 全量", ["GET /api/sync?since_seq=0", "Merge & apply overrides"], C["green"]),
     arrow(228, 133, 268, 133), arrow(468, 133, 508, 133), arrow(708, 133, 748, 133),
     f'<rect x="28" y="212" width="904" height="64" rx="10" fill="{C["amberbg"]}" stroke="{C["amber"]}" stroke-width="1.3"/>',
     f'<text class="t ct" x="46" y="238">Plan B — Offline fallback / 离线方案</text>',
     f'<text class="t cb" x="46" y="260">Server unreachable → local DeepSeek triage → changes queued in done_changes / outbox → auto-uploaded on reconnect</text>',
     f'<rect x="28" y="296" width="904" height="78" rx="10" fill="{C["greenbg"]}" stroke="{C["green"]}" stroke-width="1.3"/>',
     f'<text class="t ct" x="46" y="322">Real-time SSE / 即时同步</text>',
     f'<text class="t cb" x="46" y="344">GET /api/events?since_seq=N · 25s ping heartbeat · 60s /api/health keepalive · 150s zombie cleanup</text>',
     f'<text class="t cb" x="46" y="362">Any change broadcasts seq → both clients sync → seen_seq clears new-todo alerts on both ends</text>']
(OUT / "dataflow.svg").write_text(svg(w, h, "\n".join(b), "Sync Flow"), encoding="utf-8")

# 3) SQLite 三端关系表
w, h = 960, 330
cols = [(28, "Server / 服务端", T_SERVER, C["purple"]),
        (348, "PC Client / 电脑端", T_PC, C["blue"]),
        (668, "Android / 手机端", T_ANDROID, C["green"])]
b = [defs(),
     f'<text class="t h" x="28" y="38">Relational SQLite Schema / 三端关系化表结构</text>',
     f'<text class="t sub" x="28" y="58">No JSON text columns · WAL mode · cross-process locking</text>']
for x, title, ts, ac in cols:
    b.append(f'<rect x="{x}" y="80" width="264" height="228" rx="10" fill="{C["card"]}" stroke="{ac}" stroke-width="1.5"/>')
    b.append(f'<rect x="{x}" y="80" width="264" height="5" rx="2" fill="{ac}"/>')
    b.append(f'<text class="t ct" x="{x+14}" y="108">{esc(title)}</text>')
    b.append(f'<text class="t cb" x="{x+14}" y="128">{len(ts)} tables / 张表</text>')
    for i, t in enumerate(ts):
        b.append(f'<rect x="{x+14}" y="{140+i*19}" width="236" height="16" rx="4" fill="{C["bg"]}" stroke="{C["border"]}"/>')
        b.append(f'<text class="t" x="{x+22}" y="{152+i*19}" font-size="11" fill="{ac}">{esc(t)}</text>')
(OUT / "schema.svg").write_text(svg(w, h, "\n".join(b), "SQLite Schema"), encoding="utf-8")

# 4) UI 示意图（虚构示例文案，无任何真实数据）
w, h = 960, 430
b = [defs(),
     f'<text class="t h" x="28" y="38">UI Overview / 界面示意（示例数据，非真实待办）</text>',
     f'<text class="t sub" x="28" y="58">Three tabs on both clients · long-press menu on Android · completion time before text</text>',
     # PC 浮窗
     f'<rect x="28" y="80" width="440" height="320" rx="12" fill="{C["bg"]}" stroke="{C["blue"]}" stroke-width="2"/>',
     f'<rect x="28" y="80" width="440" height="36" rx="12" fill="{C["bluebg"]}"/>',
     f'<text class="t lbl" x="44" y="103">PC Floating Window / 电脑端浮窗 · ● Synology Online</text>',
     f'<rect x="44" y="126" width="408" height="28" rx="6" fill="{C["bluebg"]}"/>',
     f'<text class="t lbl" x="56" y="145">待办 (2)   已完成 (1)   已删除 (1)</text>']
items = ["☐  2026-12-28 09:00  提交示例材料", "☐  2026-12-29 17:00  检查示例设备", "☑  示例通知已登记", "☐  示例撤销项（已删除页可恢复）"]
for i, it in enumerate(items):
    y = 166 + i * 44
    b.append(f'<rect x="44" y="{y}" width="408" height="36" rx="6" fill="{C["card"]}" stroke="{C["border"]}"/>')
    b.append(f'<text class="t" x="56" y="{y+23}" font-size="12" fill="{C["ink"]}">{esc(it)}</text>')
b.append(f'<text class="t cb" x="44" y="382">Sort: due_time DESC, then capture time DESC · +N new alert / hover to clear</text>')
# 手机端
b += [f'<rect x="520" y="80" width="196" height="320" rx="18" fill="{C["bg"]}" stroke="{C["ink"]}" stroke-width="2"/>',
      f'<rect x="558" y="88" width="120" height="7" rx="3" fill="{C["border"]}"/>',
      f'<text class="t lbl" x="536" y="118">My Day / 我的一天</text>',
      f'<text class="t cb" x="536" y="136">v{ver} · ● 群晖在线</text>',
      f'<rect x="534" y="148" width="168" height="26" rx="6" fill="{C["bluebg"]}"/>',
      f'<text class="t" x="542" y="166" font-size="10.5" fill="{C["blue"]}">待办(2) 已完成(1) 已删除(1)</text>']
for i, it in enumerate(["☐ 09:00 示例材料", "☐ 17:00 示例设备", "☑ 示例登记"]):
    y = 184 + i * 38
    b.append(f'<rect x="534" y="{y}" width="168" height="30" rx="6" fill="{C["card"]}" stroke="{C["border"]}"/>')
    b.append(f'<text class="t" x="542" y="{y+19}" font-size="10.5" fill="{C["ink"]}">{esc(it)}</text>')
b += [f'<rect x="550" y="310" width="136" height="62" rx="8" fill="{C["amberbg"]}" stroke="{C["amber"]}" stroke-width="1.5"/>',
      f'<text class="t lbl" x="562" y="330">Long press / 长按菜单</text>',
      f'<text class="t cb" x="562" y="348">编辑  ·  日历  ·  删除</text>',
      f'<text class="t cb" x="562" y="363">（已删除页：恢复）</text>',
      f'<rect x="738" y="80" width="194" height="150" rx="10" fill="{C["card"]}" stroke="{C["border"]}"/>',
      f'<text class="t ct" x="752" y="106">Key Features</text>']
for i, ln in enumerate(["• 3-tab todo views", "•可逆完成与删除", "• DeepSeek triage", "• SSE instant sync", "• mTLS + P12", "• Base-date filter"]):
    b.append(f'<text class="t cb" x="752" y="{130+i*17}">{esc(ln)}</text>')
b += [f'<rect x="738" y="246" width="194" height="154" rx="10" fill="{C["card"]}" stroke="{C["border"]}"/>',
      f'<text class="t ct" x="752" y="272">Data Discipline</text>']
for i, ln in enumerate(["• No real chat data", "• No keys / certs", "• SQLite relational", "• Local key balance", "• Calendar sync", "• Daily backup"]):
    b.append(f'<text class="t cb" x="752" y="{296+i*17}">{esc(ln)}</text>')
(OUT / "ui-overview.svg").write_text(svg(w, h, "\n".join(b), "UI Overview"), encoding="utf-8")

print("generated:", ", ".join(p.name for p in sorted(OUT.glob("*.svg"))))
