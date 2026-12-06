# -*- coding: utf-8 -*-
"""制图规格单一真相源 —— brief.json 编译为 data/spec.json。

背景: 图名/图号/图种/吃水曾经散落在 config、layout_ao、make_webmap、
制图建议.json 四处, 靠 G18 事后检查一致性。这里把它们收敛成一份
spec.json: 所有渲染端只读它, 代码里不再出现图名字面量。
G18 因此从"检查一致性"退化为"检查没有硬编码"。

用法:
  python pipeline/spec.py            # 重新编译(brief.json -> spec.json)
  python pipeline/spec.py --print    # 打印当前规格
"""
from __future__ import print_function

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA_DIR = os.path.join(ROOT, "data")
BRIEF_PATH = os.path.join(DATA_DIR, "brief.json")
SPEC_PATH = os.path.join(DATA_DIR, "spec.json")

# 未给任务书时的演示默认(与原 config.py 默认值一致)
DEFAULTS = {
    "place": "舟山岱山海域",
    "title": "岱山长涂港及附近水域",
    "chart_no": "GBW-DEMO-001",
    "chart_type": "港湾图",
    "edition": "第一版 2026-12",
    "scale_denom": 50000,
    "safety_depth_m": 5.0,
    "draft_m": None,
    "bbox": {"lat_min": 30.170, "lat_max": 30.270,
             "lon_min": 122.060, "lon_max": 122.240},
    "outputs": ["static", "web", "geojson", "arcgis"],
    "include_demo_features": True,
    # 碍航物(明礁/暗礁/沉船)某类完全无数据时, 是否补"位置示意"占位。
    # 默认补: 图面不留空白类别, 但必须在图廓与质检报告里披露(GB 12319 图式作业)。
    # 出版级成品可置 false —— 此时缺类由 G11 判 FAIL, 强制先补实测数据。
    "hazard_schematic_fill": True,
    "requirements": "",
}

# 固定制图常数(不随任务书变化, 但属于规格的一部分, 供各端统一读取)
CONSTANTS = {
    "projection": "墨卡托",
    "crs_note": "2000国家大地坐标系(航海用途等同WGS-84)",
    "sounding_datum": "理论最低潮面",
    "height_datum": "1985国家高程基准",
    "unit": "米",
    "grid_interval_min": 2,
    "magnetic": {"variation": "磁差 4°30′西", "annual_change": "年差约 6′东",
                 "year": 2026},
    "tides": [["平均高潮面", "3.8 m"], ["平均低潮面", "1.2 m"],
              ["平均海面", "2.5 m"], ["理论最低潮面", "0.0 m (深度基准)"]],
}


def load_brief():
    if not os.path.exists(BRIEF_PATH):
        return {}
    with open(BRIEF_PATH, encoding="utf-8") as f:
        return json.load(f)


def compile_spec(brief=None):
    """任务书 -> 规格。吃水 -> 安全水深(加 0.5m 富余)的推导也在这里完成。"""
    brief = dict(brief if brief is not None else load_brief())
    s = dict(DEFAULTS)
    s.update({k: v for k, v in brief.items() if v is not None})
    bbox = dict(DEFAULTS["bbox"])
    bbox.update(brief.get("bbox") or {})
    s["bbox"] = bbox

    draft = brief.get("draft_m")
    if draft is not None and brief.get("safety_depth_m") is None:
        s["safety_depth_m"] = round(float(draft) + 0.5, 2)
    s["draft_m"] = draft

    # 图名必须由任务书/地名推导, 且以图种结尾(G18 依赖此约束)
    title = brief.get("title") or ""
    place = brief.get("place") or s["place"]
    ctype = s["chart_type"]
    if not title or not title.endswith(ctype):
        base = title or (place + "及附近")
        s["title"] = base.rstrip("水域") + ctype
    if not s.get("chart_no") or s["chart_no"] == DEFAULTS["chart_no"]:
        s["chart_no"] = brief.get("brief_id") or _auto_no()

    s["chart"] = {
        "title": s["title"], "chart_no": s["chart_no"],
        "chart_type": ctype, "edition": s["edition"],
        "scale_denom": s["scale_denom"], "safety_depth_m": s["safety_depth_m"],
        "draft_m": draft, "outputs": list(s["outputs"]),
        "requirements": s["requirements"],
    }
    for k, v in CONSTANTS.items():
        s[k] = v
    s["chart"].update({k: CONSTANTS[k] for k in
                       ("projection", "crs_note", "sounding_datum",
                        "height_datum", "unit", "grid_interval_min")})
    s["include_demo_features"] = bool(brief.get(
        "include_demo_features", DEFAULTS["include_demo_features"]))
    s["hazard_schematic_fill"] = bool(brief.get(
        "hazard_schematic_fill", DEFAULTS["hazard_schematic_fill"]))
    s["chart"]["hazard_schematic_fill"] = s["hazard_schematic_fill"]
    s["compiled_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    raw = json.dumps(s, ensure_ascii=False, sort_keys=True).encode("utf-8")
    s["spec_hash"] = hashlib.sha256(raw).hexdigest()[:16]
    return s


def _auto_no():
    return "GBW-" + datetime.now().strftime("%Y%m%d-%H%M")


def load(force=False):
    """读取 spec.json; brief.json 更新时自动重编译。无 brief 时生成默认规格。"""
    need = force or not os.path.exists(SPEC_PATH)
    if not need and os.path.exists(BRIEF_PATH):
        need = os.path.getmtime(BRIEF_PATH) > os.path.getmtime(SPEC_PATH)
    if need:
        spec = compile_spec()
        with open(SPEC_PATH, "w", encoding="utf-8") as f:
            json.dump(spec, f, ensure_ascii=False, indent=2)
        return spec
    with open(SPEC_PATH, encoding="utf-8") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser(description="编译制图规格 brief.json -> spec.json")
    ap.add_argument("--print", action="store_true", help="打印编译后的规格")
    ap.add_argument("--force", action="store_true", help="强制重编译")
    args = ap.parse_args()
    s = load(force=args.force)
    print("[spec] ->", SPEC_PATH)
    print("[spec] hash", s["spec_hash"], "|", s["title"], "|", s["chart_no"])
    if args.print:
        print(json.dumps(s, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
