#!/usr/bin/env python3
"""从用户提供的 5 张原始截图自动裁切有效区域并打码敏感信息。

所有打码坐标使用【原图 1080x2400 绝对坐标】，脚本自动换算为裁剪后相对坐标。
输出: docs/images/screenshots/*.png（可直接放入 GitHub README）
"""
import sys
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "images" / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)
SRC = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "docs" / "images" / "_raw"

files = sorted(list(SRC.glob("*.jpg")) + list(SRC.glob("*.png")))
assert len(files) == 5, f"预期 5 张截图，实际 {len(files)}"

MASK, BORDER = "#E2E8F0", "#94A3B8"

def process(path, crop, masks, name, padding=0):
    im = Image.open(path).convert("RGB")
    im = im.crop(crop)
    d = ImageDraw.Draw(im)
    for (x1, y1, x2, y2) in masks:
        r = (x1 - crop[0] - padding, y1 - crop[1] - padding,
             x2 - crop[0] + padding, y2 - crop[1] + padding)
        d.rounded_rectangle(r, radius=8, fill=MASK, outline=BORDER, width=2)
    im.save(OUT / name, "PNG", optimize=True)
    print(name, im.size, "masks:", len(masks))

# 1) 电脑端浮窗：裁掉桌面背景、PDF 图标与下方 VSCode；遮盖底部余额/token 统计
process(files[0], (245, 555, 830, 1460), [
    (245, 1300, 830, 1460),
], "pc-floating-window.png")

# 2) 电脑端启动/采集日志：仅保留黑色控制台窗口
process(files[1], (10, 748, 1068, 1265), [], "pc-startup-log.png")

# 3) 手机端设置（DeepSeek 与身份）：裁掉状态栏
process(files[2], (0, 120, 1080, 2280), [
    (540, 165, 790, 275),     # 余额区域
    (55, 455, 900, 575),      # 客户端标识
    (55, 1670, 1020, 1930),   # 个人身份说明区域
], "android-settings-triage.png", padding=6)

# 4) 手机端设置（权限与群晖）：裁掉状态栏
process(files[3], (0, 120, 1080, 2280), [
    (540, 165, 790, 275),     # 余额区域
    (40, 1760, 1020, 1855),   # 群晖状态行中的地址
    (40, 1965, 1020, 2145),   # 群晖地址标签与域名
    (0, 2135, 1020, 2400),    # 客户端标识
], "android-settings-connection.png", padding=6)

# 5) 手机端「我的一天」主页面：裁掉状态栏；遮盖余额
process(files[4], (0, 120, 1080, 2280), [
    (345, 160, 600, 250),     # 余额区域
], "android-home.png", padding=6)
