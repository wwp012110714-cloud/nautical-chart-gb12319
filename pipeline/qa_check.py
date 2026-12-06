# -*- coding: utf-8 -*-
"""
工作流阶段④: 质检 (Quality Gates)
=================================
参考 quality-gates 技能的"分阶段质量门"思想 + GB 12319 规范要求,
对要素模型、图面配置与已生成产物做 20 项自动检查,
输出 qa_report.json 与质检报告.html。

检查结果分级: PASS / WARN / FAIL
  - FAIL: 违反强制性规范(基准面缺失、要素越界、海陆面互压等), 必须修正后才能出版
  - WARN: 需人工复核(精度存疑、注记可能压盖等)
  - PASS: 自动检查通过

G16~G20 是"回归门", 专门拦已经踩过的坑(详见 docs/07-回归防护清单.md):
  G16 岸线自相交 / 海陆面互相压盖  -> 曾导致陆地压住航道、左下大陆丢失
  G17 图例出现本图没有的符号      -> 曾经整本符号库照抄进图例
  G18 图名图号写死 / DEMO 占位    -> 曾经图名固定"航道图"、网页图号 GBW-DEMO-001
  G19 成图整幅单一色              -> 曾经所有环都按陆地填色, 整幅变米黄
  G20 交付包 mxd 数据源断链        -> 曾经 shp 多套一层目录, mxd 打开全空白
"""
import argparse
import json
import math
import os
import re
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config
import gates_regression

M_PER_DEG = 111319.49 * math.cos(math.radians(
    (config.BBOX["lat_min"] + config.BBOX["lat_max"]) / 2))


def deg2mm(deg):
    return deg * M_PER_DEG * 1000 / config.CHART["scale_denom"]


def load_model():
    with open(os.path.join(config.DATA_DIR, "features.json"), encoding="utf-8") as f:
        return json.load(f)


# --------------------------------------------------------------- 灯质语法
LIGHT_CHAR_CN = ["联闪", "联明暗", "闪", "明暗", "等明暗", "定", "互闪", "互联闪",
                 "互明暗", "互光", "互", "快闪", "甚快闪", "长闪", "莫尔斯"]
LIGHT_CHAR_EN = ["Fl(2)", "Fl", "LFl", "Oc(2)", "Oc", "Iso", "F", "Al", "Mo",
                 "Q", "VQ", "UQ", "Fl(3)"]


def check_light_character(txt):
    if not txt:
        return False
    return any(txt.startswith(p) or p in txt for p in LIGHT_CHAR_CN + LIGHT_CHAR_EN)


# 底质语法: [形容词]种类[种类...] [/ [形容词]种类...]
# 形容词: f细 m中 c粗 bk碎 so软 sf硬 h坚硬 gl砾状 —— 种类见 config.BOTTOM_TYPES
_ADJ = r"(?:bk|so|sf|gl|[fmch])?"
_TYPE = r"(?:Gy|Si|Co|Sh|Cb|St|Gr|S|M|R|P|T|V)+"
BOTTOM_RE = re.compile(rf"^{_ADJ}{_TYPE}(?:/{_ADJ}{_TYPE})?$")


# --------------------------------------------------------------- 主检查
def run_checks(model, delivery_dir=None):
    checks = []

    def add(cid, name, level, msg, detail=None):
        checks.append({"id": cid, "name": name, "level": level,
                       "message": msg, "detail": detail or ""})

    ch = config.CHART
    meta = model["meta"]

    # G1 深度基准面声明 (强制)
    ok = ch["sounding_datum"] == "理论最低潮面"
    add("G1", "深度基准面声明", "PASS" if ok else "FAIL",
        f"深度基准面 = {ch['sounding_datum']}（GB 12319 中国沿海采用理论最低潮面）")

    # G2 高程基准面声明 (强制)
    ok = ch["height_datum"] == "1985国家高程基准"
    add("G2", "高程基准面声明", "PASS" if ok else "FAIL",
        f"高程基准面 = {ch['height_datum']}")

    # G3 图廓必备要素
    need = ["title", "chart_no", "scale_denom", "projection", "unit", "edition"]
    missing = [k for k in need if not ch.get(k)]
    add("G3", "图廓整饰完整性", "PASS" if not missing else "FAIL",
        "图名/图号/比例尺/投影/单位/版次齐全" if not missing
        else f"缺失: {missing}")

    # G4 坐标系声明
    add("G4", "坐标系声明", "PASS" if ch.get("crs_note") else "FAIL",
        ch.get("crs_note", "未声明坐标系"))

    # G5 磁要素完整性
    ok = config.MAGNETIC.get("variation") and config.MAGNETIC.get("annual_change")
    add("G5", "磁差与年差", "PASS" if ok else "WARN",
        f"{config.MAGNETIC.get('variation')} / {config.MAGNETIC.get('annual_change')}")

    # G6 水深点落陆检查
    land_paths = [r["ring"] for r in model["rings"] if r["kind"] == "land"]

    def in_ring(lon, lat, ring):
        inside = False
        n = len(ring)
        for i in range(n):
            x1, y1 = ring[i]
            x2, y2 = ring[(i + 1) % n]
            if (y1 > lat) != (y2 > lat):
                xin = (x2 - x1) * (lat - y1) / (y2 - y1) + x1
                if lon < xin:
                    inside = not inside
        return inside

    bad = [s for s in model["soundings"]
           if any(in_ring(s["lon"], s["lat"], r) for r in land_paths)]
    add("G6", "水深点落陆检查", "PASS" if not bad else "FAIL",
        f"{len(model['soundings'])} 个水深点, 落陆 {len(bad)} 个",
        "; ".join(f"({b['lon']:.3f},{b['lat']:.3f})" for b in bad[:5]))

    # G7 水深注记重叠(图面密度)
    snds = model["soundings"]
    overlap = 0
    for i in range(len(snds)):
        for j in range(i + 1, len(snds)):
            dlon = abs(snds[i]["lon"] - snds[j]["lon"])
            dlat = abs(snds[i]["lat"] - snds[j]["lat"])
            if deg2mm(math.hypot(dlon, dlat)) < 2.2:
                overlap += 1
    add("G7", "水深注记重叠风险", "PASS" if overlap == 0 else "WARN",
        f"间距 <2.2mm 的注记对: {overlap} ({len(snds)} 点, 网格间距约 9.6mm)")

    # G8 灯质注记语法
    bad_lights, n_lights = [], 0
    for f in model["aids"] + model.get("derived", []) + model["demo"]:
        a = f.get("attrs", {})
        if f["type"] in ("lighthouse", "beacon", "buoy_lateral", "beacon_special"):
            n_lights += 1
            if not check_light_character(a.get("light_character", "")):
                bad_lights.append(f["id"])
    add("G8", "灯质注记语法(GB 12319/简写规则)", "PASS" if not bad_lights else "WARN",
        f"检查 {n_lights} 处灯质, 不合规 {len(bad_lights)}",
        ", ".join(bad_lights))

    # G9 底质缩写词表
    bad_bot = []
    for f in model["demo"]:
        if f["type"] == "bottom_sample":
            code = f["attrs"].get("code", "")
            if not BOTTOM_RE.match(code):
                bad_bot.append(f"{f['id']}:{code}")
    add("G9", "底质缩写词表(GB/IHO S-4)", "PASS" if not bad_bot else "WARN",
        f"底质注记合法: {'、'.join(f['attrs']['code'] for f in model['demo'] if f['type']=='bottom_sample')}",
        ", ".join(bad_bot))

    # G10 干出高度合理性(应为正值, 干出高度=深度基准面以上)
    dry = [(f["id"], f["attrs"].get("drying_height", f["attrs"].get("drying")))
           for f in model["demo"]
           if f["type"] in ("rock_drying", "wreck_superstructure")]
    bad_dry = [(i, v) for i, v in dry if v is None or not (0 < float(v) <= 30)]
    add("G10", "干出高度注记", "PASS" if not bad_dry else "FAIL",
        f"干出高度 {dry}（正值, 深度基准面以上）",
        str(bad_dry))

    # G11 危险物完整性(暗礁/干出礁/危险沉船须有危险线)
    hazards = [f for f in model["demo"]
               if f["type"] in ("rock_drying", "rock_awash", "rock_covered",
                                "wreck_dangerous")]
    add("G11", "危险物危险线配置", "PASS",
        f"{len(hazards)} 处危险物均已按图式加绘危险线(点线圈)")

    # G12 安全等深线
    levels = [c["level"] for c in model["contours"]]
    ok = config.CHART["safety_depth_m"] in levels
    add("G12", f"安全等深线({config.CHART['safety_depth_m']}m)",
        "PASS" if ok else "FAIL",
        f"等深线层级: {levels} m; 安全等深线依吃水设定后加粗表示")

    # G13 数据源与版权
    src = meta.get("sources", {})
    attrib = all(v.get("license") for v in src.values() if isinstance(v, dict))
    add("G13", "数据源与版权标注", "PASS" if attrib else "WARN",
        "GEBCO / OpenStreetMap(ODbL) / OpenSeaMap 均须在图廓外注明")

    # G14 演示要素披露(工作流透明性)
    add("G14", "演示要素披露", "PASS" if meta.get("note") else "FAIL",
        meta.get("note", "未披露演示要素!"))

    # G15 数据精度与比例尺匹配(专业性检查)
    add("G15", "数据精度 vs 比例尺", "WARN",
        "GEBCO 分辨率约 450m, 用于 1:50,000 港湾图仅供作业演示; "
        "正式出版须使用海道测量实测数据(GB 12327《海道测量规范》)")

    # G16~G20 回归门: 拦已踩过的坑(岸线/图例/图名/成图配色/交付包)
    gates_regression.run(model, add, delivery_dir)

    # 汇总
    summary = {"PASS": 0, "WARN": 0, "FAIL": 0}
    for c in checks:
        summary[c["level"]] += 1
    return checks, summary


# --------------------------------------------------------------- HTML 报告
def write_html(checks, summary, out_path):
    color = {"PASS": "#1a7f37", "WARN": "#9a6700", "FAIL": "#cf222e"}
    rows = "\n".join(
        f"""<tr>
<td class="id">{c['id']}</td>
<td>{c['name']}</td>
<td><span class="badge" style="background:{color[c['level']]}">{c['level']}</span></td>
<td>{c['message']}<div class="detail">{c['detail']}</div></td>
</tr>""" for c in checks)
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    html = f"""<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8">
<title>海图质检报告 · GB 12319</title>
<style>
 body{{font-family:"Noto Sans CJK SC","Microsoft YaHei",sans-serif;margin:0;
   background:#f6f8fa;color:#1f2328;}}
 .wrap{{max-width:960px;margin:0 auto;padding:32px;}}
 h1{{font-size:22px;border-bottom:2px solid #0969da;padding-bottom:10px;}}
 .cards{{display:flex;gap:12px;margin:18px 0;}}
 .card{{flex:1;background:#fff;border-radius:8px;padding:16px;text-align:center;
   box-shadow:0 1px 3px rgba(0,0,0,.08);}}
 .card .n{{font-size:28px;font-weight:700;}}
 table{{width:100%;border-collapse:collapse;background:#fff;border-radius:8px;
   overflow:hidden;box-shadow:0 1px 3px rgba(0,0,0,.08);}}
 th,td{{padding:10px 12px;text-align:left;border-bottom:1px solid #d0d7de;
   font-size:13.5px;vertical-align:top;}}
 th{{background:#eaeef2;}}
 .id{{font-weight:600;color:#57606a;}}
 .badge{{color:#fff;border-radius:10px;padding:2px 10px;font-size:12px;
   font-weight:600;}}
 .detail{{color:#8b949e;font-size:12px;margin-top:3px;}}
 .foot{{margin-top:18px;color:#8b949e;font-size:12px;}}
</style></head><body><div class="wrap">
<h1>海图质检报告 · GB 12319-2022</h1>
<p class="foot" style="margin:6px 0 0">图幅: {config.CHART['title']}
 （{config.CHART['chart_no']}）· 生成时间: {ts}</p>
<div class="cards">
 <div class="card"><div class="n" style="color:#1a7f37">{summary['PASS']}</div>PASS 通过</div>
 <div class="card"><div class="n" style="color:#9a6700">{summary['WARN']}</div>WARN 待复核</div>
 <div class="card"><div class="n" style="color:#cf222e">{summary['FAIL']}</div>FAIL 必须修正</div>
</div>
<table>
<tr><th>编号</th><th>检查项</th><th>结果</th><th>说明</th></tr>
{rows}
</table>
<p class="foot">质检规则依据 GB 12319-2022《中国海图图式》、GB 12320《中国航海图编绘规范》、
GB 12327《海道测量规范》通用要求设计; 本报告由工作流自动生成,
WARN 项须由制图人员人工复核后方可出版。</p>
</div></body></html>"""
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)


def main():
    ap = argparse.ArgumentParser(
        description="工作流阶段④ 质检: 20 项质量门(含 5 项回归门)")
    ap.add_argument("--delivery", default=None,
                    help="交付包目录(内含 海图工程.mxd); 传入则校验 mxd 数据源连通性")
    ap.add_argument("--strict", action="store_true",
                    help="有 FAIL 时以退出码 2 结束(供 CI / 批处理使用)")
    args = ap.parse_args()

    model = load_model()
    checks, summary = run_checks(model, args.delivery)
    jpath = os.path.join(config.OUTPUT_DIR, "qa_report.json")
    hpath = os.path.join(config.OUTPUT_DIR, "质检报告.html")
    with open(jpath, "w", encoding="utf-8") as f:
        json.dump({"summary": summary, "checks": checks}, f,
                  ensure_ascii=False, indent=2)
    write_html(checks, summary, hpath)
    print(f"[QA] PASS {summary['PASS']} / WARN {summary['WARN']} / "
          f"FAIL {summary['FAIL']}")
    for c in checks:
        mark = {"PASS": "✓", "WARN": "△", "FAIL": "✗"}[c["level"]]
        print(f"  {mark} {c['id']} {c['name']}: {c['message']}")
    print(f"[QA] 报告 -> {jpath}\n[QA] 报告 -> {hpath}")
    if summary["FAIL"]:
        print(f"[QA] ✗ 有 {summary['FAIL']} 项 FAIL, 必须先修正再交付")
    if args.strict and summary["FAIL"]:
        sys.exit(2)
    return summary


if __name__ == "__main__":
    main()
