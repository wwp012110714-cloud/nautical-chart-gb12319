# -*- coding: utf-8 -*-
"""
工作流阶段⑥: 交互式动态海图 (MapLibre GL JS) v3
============================================
输出: output/webmap.html —— 完全自包含的单文件动态海图
      (MapLibre 库/样式/字形/数据/符号全部内嵌, file:// 双击即可打开)

v3「夜航舰桥」(frontend-design 规范 + 第一步静态海图的动态化):
  1. 继承静态海图(阶段③)的 GB 12319 图式与内容: 同一要素模型/符号/注记/图廓信息
  2. 灯质动态: 航标按真实灯质节奏闪烁(闪/联闪/明暗/定/莫尔斯, 周期精确)
  3. 潮汐控制台: 潮高滑杆+涨落潮模拟; 实时安全水深分析(不足标红), 干出物露出预警
  4. 要素悬停查询/图层开关/罗经花/比例尺
  5. 视觉: 深海蓝舰桥仪表框 + 纸白面板 + 黄铜仪器点缀, 宋体图名/雅黑读数

制图表达仍遵循 maplibre-cartography: 浅底图深字+白半透光晕, 图层顺序底→陆→线→点→注记。
"""
import base64
import json
import os
import re
import sys

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.path import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config
import gb12319 as gb
import legend as legend_mod
import confidence as conf_mod
import qa_overlay as qa_mod

LEVELS = [-500, 0, 2, 5, 10, 20, 500]
BAND_COLORS = {1: "#A9CFE4", 2: "#C3DDEE", 3: "#DAEAF3",
               4: "#EDF4F8", 5: "#FFFFFF"}

LIGHT_COLORS = {"红": "#e0453d", "r": "#e0453d", "red": "#e0453d",
                "绿": "#2e9e5b", "g": "#2e9e5b", "green": "#2e9e5b",
                "黄": "#e8b93a", "y": "#e8b93a", "yellow": "#e8b93a",
                "白": "#fff6df", "w": "#fff6df", "white": "#fff6df"}


# ===================================================== 分层设色多边形
def tint_features(grid):
    """GEBCO 网格 -> 等值面分层多边形(与静态图同一算法)。"""
    lats = grid["lats"]
    lons = grid["lons"]
    Z = np.array(grid["z"])
    X, Y = np.meshgrid(lons, lats)
    fig, ax = plt.subplots()
    cs = ax.contourf(X, Y, Z, levels=LEVELS)
    feats = []
    for bi in range(1, 6):
        segs = cs.allsegs[bi]
        kinds_arr = cs.allkinds[bi] or [None] * len(segs)
        for seg, kinds in zip(segs, kinds_arr):
            if len(seg) == 0:
                continue
            if kinds is None:          # 新版 matplotlib 个别段不给 codes
                kinds = [Path.LINETO] * len(seg)
                kinds[0] = Path.MOVETO
            rings, cur = [], []
            for (x, y), k in zip(seg, kinds):
                if k == Path.MOVETO and cur:
                    rings.append(cur)
                    cur = []
                cur.append((round(x, 5), round(y, 5)))
            if cur:
                rings.append(cur)
            for ring in rings:
                if len(ring) < 4:
                    continue
                if ring[0] != ring[-1]:
                    ring = ring + [ring[0]]
                feats.append({"type": "Feature",
                              "geometry": {"type": "Polygon",
                                           "coordinates": [ring]},
                              "properties": {"band": bi}})
    plt.close(fig)
    return feats


# ===================================================== GB12319 符号图标
class _Shim:
    scale_denom, lat_mid = 1000, 0

    def __init__(self, font, colors):
        self.font, self.colors = font, colors

    def mm2deg(self, mm):
        return mm

    def pt(self, mm):
        return mm * 2.8346


ICON_DEFS = [
    ("ic_rock_exposed", lambda a, s, x, y: gb.rock_exposed(a, s, x, y)),
    ("ic_rock_drying",  lambda a, s, x, y: gb.rock_drying(a, s, x, y, 1.8)),
    ("ic_rock_awash",   gb.rock_awash),
    ("ic_rock_covered", lambda a, s, x, y: gb.rock_covered(a, s, x, y)),
    ("ic_wreck_danger", gb.wreck_dangerous),
    ("ic_wreck_depth",  lambda a, s, x, y: gb.wreck_known_depth(a, s, x, y, 12)),
    ("ic_wreck_super",  gb.wreck_superstructure),
    ("ic_lighthouse",   gb.lighthouse),
    ("ic_beacon",       gb.beacon),
    ("ic_buoy_port",    lambda a, s, x, y: gb.buoy_lateral(a, s, x, y, "port")),
    ("ic_buoy_star",    lambda a, s, x, y: gb.buoy_lateral(a, s, x, y, "starboard")),
    ("ic_buoy_special", gb.buoy_special),
    ("ic_virtual",      gb.virtual_aton),
    ("ic_anchor",       gb.anchor_symbol),
    ("ic_wind",         gb.wind_turbine),
]


def render_icons(px=48, mm=8.0):
    from matplotlib import font_manager
    if os.path.exists(config.FONT_PATH):
        font_manager.fontManager.addfont(config.FONT_PATH)
        name = font_manager.FontProperties(fname=config.FONT_PATH).get_name()
        plt.rcParams["font.family"] = name
        plt.rcParams["axes.unicode_minus"] = False
    st = _Shim(config.STYLE["font"], config.STYLE)
    dpi = 96
    out = {}
    for name, fn in ICON_DEFS:
        fig = plt.figure(figsize=(px / dpi, px / dpi), dpi=dpi)
        fig.patch.set_visible(False)
        ax = fig.add_axes([0, 0, 1, 1])
        ax.set_xlim(0, mm)
        ax.set_ylim(0, mm)
        ax.set_aspect("equal")
        ax.axis("off")
        ax.patch.set_visible(False)
        fn(ax, st, mm / 2, mm / 2)
        fig.canvas.draw()
        buf = np.asarray(fig.canvas.buffer_rgba()).copy()
        plt.close(fig)
        # DOM <img> 需要 PNG 编码字节(非裸 RGBA)
        from PIL import Image
        from io import BytesIO
        bio = BytesIO()
        Image.fromarray(buf).save(bio, format="PNG")
        out[name] = [px, base64.b64encode(bio.getvalue()).decode()]
    return out


# ===================================================== 灯质解析
def parse_light(a):
    """灯质注记 -> 动画参数 {type, group, period, color}。"""
    ch_ = str(a.get("light_character") or "")
    if not ch_:
        return None
    grp = 1
    m = re.search(r"[(（](\d+)[)）]", ch_)
    if m:
        grp = int(m.group(1))
    if "联明暗" in ch_ or ch_.startswith("Oc("):
        typ = "occult"
    elif "联闪" in ch_ or "互联闪" in ch_ or "互闪" in ch_ or "Fl(" in ch_:
        typ = "flash"
    elif "莫尔斯" in ch_ or "Mo" in ch_:
        typ = "morse"
    elif "等明暗" in ch_ or "Iso" in ch_:
        typ = "iso"
    elif "明暗" in ch_ or ch_.startswith("Oc"):
        typ = "occult"
    elif "定" in ch_ or ch_.strip() == "F":
        typ = "fixed"
    elif "闪" in ch_ or "Fl" in ch_:
        typ = "flash"
    else:
        typ = "flash"
    per = a.get("light_period")
    try:
        per = float(per)
    except (TypeError, ValueError):
        per = 6.0
    col = None
    ch_low = str(a.get("light_colour") or "").lower()
    for k, v in LIGHT_COLORS.items():
        if k in ch_ or k == ch_low:
            col = v
            break
    if col is None:
        col = LIGHT_COLORS.get(ch_low, "#fff6df")
    return {"type": typ, "group": grp, "period": per, "color": col}


# ===================================================== 要素收集
ICON_FOR_TYPE = {
    "rock_exposed": "ic_rock_exposed", "rock_drying": "ic_rock_drying",
    "rock_awash": "ic_rock_awash", "rock_covered": "ic_rock_covered",
    "wreck_dangerous": "ic_wreck_danger", "wreck_known_depth": "ic_wreck_depth",
    "wreck_superstructure": "ic_wreck_super", "lighthouse": "ic_lighthouse",
    "beacon": "ic_beacon", "beacon_special": "ic_buoy_special",
    "virtual_aton": "ic_virtual",
}

TYPE_NAMES = {
    "rock_exposed": "明礁", "rock_drying": "干出礁", "rock_awash": "适淹礁",
    "rock_covered": "暗礁", "wreck_dangerous": "沉船(危险)",
    "wreck_known_depth": "沉船(已知深度)", "wreck_superstructure": "沉船(干出)",
    "lighthouse": "灯塔", "beacon": "灯桩", "buoy_lateral": "侧面标",
    "beacon_special": "专用标", "virtual_aton": "AIS虚拟航标",
    "anchorage": "锚地", "pipeline": "海底管线", "restricted_area": "禁锚区",
    "shoal": "浅滩", "deep_channel": "深水航道", "separation_zone": "分隔线",
}


def _sanitize(txt):
    """注记字符集检查: 本地字形只覆盖 CJK 汉字, 全角/异体标点转半角或剔除。"""
    trans = {ord(a): b for a, b in zip(
        "（）【】，。：；！？“”‘’—",
        "()[],.:;!?\"\"''-")}
    t = (txt or "").translate(trans)
    # 剩余 CJK 笔画/标点区与全角区字符一律剔除(避免请求多余字形区段)
    return re.sub(r"[　-〿！-￯‘’“”—…]", "", t)


def build_layers(model):
    feats = model["aids"] + model.get("derived", []) + model["demo"]

    def gj(features):
        return {"type": "FeatureCollection", "features": features}

    def geom(f):
        g = f["geom"]
        if g["kind"] == "point":
            return {"type": "Point", "coordinates": g["coords"]}
        if g["kind"] == "line":
            return {"type": "LineString", "coordinates": g["coords"]}
        ring = g["coords"] + [g["coords"][0]]
        return {"type": "Polygon", "coordinates": [ring]}

    def props(f):
        a = f.get("attrs", {})
        t = f["type"]
        label = a.get("name", "")
        if t == "rock_drying":
            label = f"{label} 干出{a.get('drying_height', '')}m"
        if t == "dredged_channel":
            label = f"{label} {a.get('dredged_depth', '')}m"
        icon = ICON_FOR_TYPE.get(t)
        if t == "buoy_lateral":
            icon = ("ic_buoy_port" if a.get("side") == "port"
                    else "ic_buoy_star")
        p = {"type": t, "label": _sanitize(label),
             "kind": TYPE_NAMES.get(t, t), "icon": icon or "ic_anchor",
             "source": f.get("source", "")}
        lt = parse_light(a)
        if lt:
            p["light"] = lt
            ch_ = str(a.get("light_character") or "")
            per = a.get("light_period")
            p["light_note"] = _sanitize(f"{ch_}{per}s" if per else ch_)
        for k in ("drying_height", "drying", "depth", "height", "range",
                  "dredged_depth"):
            if a.get(k) is not None:
                p[k] = a[k]
        return p

    # 陆/水分源: 只有 kind=land 的环才能填陆地色, 否则水域会被米黄盖住
    land, water, lines, areas, hazards, aids = [], [], [], [], [], []
    seen_ring = set()
    for r in model["rings"]:
        key = tuple((round(x, 6), round(y, 6)) for x, y in r["ring"])
        if key in seen_ring or tuple(reversed(key)) in seen_ring:
            continue
        seen_ring.add(key)
        ring = r["ring"] + [r["ring"][0]]
        feat = {"type": "Feature",
                "geometry": {"type": "Polygon", "coordinates": [ring]},
                "properties": {"kind": r["kind"]}}
        (land if r["kind"] == "land" else water).append(feat)
    contours = []
    for c in model["contours"]:
        for path in c["paths"]:
            contours.append({
                "type": "Feature",
                "geometry": {"type": "LineString", "coordinates": path},
                "properties": {"level": c["level"],
                               "safety": c["level"] == config.CHART["safety_depth_m"]}})
    for f in feats:
        ft = {"type": "Feature", "geometry": geom(f), "properties": props(f)}
        t = f["type"]
        if t in ("rock_exposed", "rock_drying", "rock_awash", "rock_covered",
                 "wreck_dangerous", "wreck_known_depth", "wreck_superstructure"):
            hazards.append(ft)
        elif t in ("lighthouse", "beacon", "buoy_lateral", "beacon_special",
                   "virtual_aton"):
            aids.append(ft)
        elif t in ("pipeline", "dredged_channel", "separation_zone",
                   "deep_channel"):
            lines.append(ft)
        elif t in ("wind_farm", "restricted_area", "anchorage", "shoal"):
            areas.append(ft)

    # 锚地锚符号 + 风机阵列(线/面要素的示意点)
    for f in feats:
        if f["type"] == "anchorage":
            c = f["geom"]["coords"][len(f["geom"]["coords"]) // 2]
            aids.append({"type": "Feature",
                         "geometry": {"type": "Point", "coordinates": c},
                         "properties": {"type": "anchorage_pt", "label": "",
                                        "kind": "锚地", "icon": "ic_anchor",
                                        "source": f.get("source", "")}})
        if f["type"] == "wind_farm":
            xs = [p[0] for p in f["geom"]["coords"]]
            ys = [p[1] for p in f["geom"]["coords"]]
            for i in range(6):
                r_i, c_i = divmod(i, 3)
                gx = min(xs) + (max(xs) - min(xs)) * (0.18 + 0.32 * c_i)
                gy = max(ys) - (max(ys) - min(ys)) * (0.24 + 0.28 * r_i)
                aids.append({"type": "Feature",
                             "geometry": {"type": "Point",
                                          "coordinates": [round(gx, 5), round(gy, 5)]},
                             "properties": {"type": "wind_turbine", "label": "",
                                            "kind": "风力涡轮机",
                                            "icon": "ic_wind", "source": ""}})

    snd = [{"type": "Feature",
            "geometry": {"type": "Point", "coordinates": [s["lon"], s["lat"]]},
            "properties": {"depth": s["depth"]}}
           for s in model["soundings"]]
    grat = []
    b = config.BBOX
    step = config.CHART["grid_interval_min"] / 60.0
    v = (int(b["lat_min"] / step) + 1) * step
    while v < b["lat_max"]:
        grat.append({"type": "Feature", "geometry": {"type": "LineString",
                     "coordinates": [[b["lon_min"], v], [b["lon_max"], v]]},
                     "properties": {}})
        v += step
    v = (int(b["lon_min"] / step) + 1) * step
    while v < b["lon_max"]:
        grat.append({"type": "Feature", "geometry": {"type": "LineString",
                     "coordinates": [[v, b["lat_min"]], [v, b["lat_max"]]]},
                     "properties": {}})
        v += step

    tints = tint_features(model["grid"])
    return {"tints": gj(tints), "land": gj(land), "water": gj(water),
            "contours": gj(contours),
            "lines": gj(lines), "areas": gj(areas), "hazards": gj(hazards),
            "aids": gj(aids), "soundings": gj(snd), "graticule": gj(grat)}


# ===================================================== HTML 模板(夜航舰桥)
HTML = r"""<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__ · 动态海图</title>
<script>__ML_JS__</script>
<style>
:root{
  --abyss:#0A1F33;
  --abyss-2:#122B44;
  --paper:#F6F4EE;
  --brass:#C9A227;
  --signal:#C2352C;
  --green:#2E7D4F;
  --ink:#17222B;
  --serif:"Songti SC","STSong","SimSun","Noto Serif CJK SC",serif;
  --sans:"Microsoft YaHei","PingFang SC","Noto Sans CJK SC",sans-serif;
}
*{box-sizing:border-box}
html,body{margin:0;height:100%;font-family:var(--sans);background:var(--abyss);
  color:var(--paper);overflow:hidden}
#map{position:absolute;inset:0}

/* 舰桥仪表面板 */
.panel{position:absolute;z-index:5;background:rgba(10,31,51,.82);
  border:1px solid rgba(201,162,39,.35);border-radius:10px;
  backdrop-filter:blur(10px);-webkit-backdrop-filter:blur(10px);
  box-shadow:0 12px 32px rgba(4,14,24,.45)}
.panel.paper{background:rgba(246,244,238,.93);color:var(--ink);
  border-color:rgba(23,34,43,.18)}

/* 图名牌(左上) */
#chart-title{top:34px;left:18px;padding:18px 22px 14px;max-width:420px}
#chart-title h1{font-family:var(--serif);font-weight:700;font-size:26px;
  letter-spacing:.06em;margin:0 0 10px;color:#fff}
#chart-title h1 span{display:block;font-family:var(--sans);font-size:11px;
  letter-spacing:.35em;color:var(--brass);font-weight:400;margin-bottom:6px}
.meta{display:grid;grid-template-columns:auto 1fr;gap:4px 14px;font-size:12px;
  color:rgba(246,244,238,.72);line-height:1.5;margin:0}
.meta dt{color:rgba(201,162,39,.9)}
.meta dd{margin:0}

/* 演示声明 */
#notice{position:absolute;z-index:6;left:18px;right:18px;top:0;
  background:var(--signal);color:#fff;font-size:11.5px;letter-spacing:.08em;
  text-align:center;padding:3px 0;border-radius:0 0 8px 8px;opacity:.92}

/* 潮汐台(右上) */
#tide-box{top:34px;right:18px;width:250px;padding:16px 18px 14px}
#tide-box .readout{display:flex;align-items:baseline;gap:10px;margin-bottom:2px}
#tide-box .val{font-family:var(--serif);font-size:40px;line-height:1;
  color:#fff;font-variant-numeric:tabular-nums}
#tide-box .unit{font-size:12px;color:rgba(246,244,238,.65);line-height:1.5}
#tide-box .state{font-size:11.5px;color:var(--brass);margin:6px 0 12px}
#tide-slider{width:100%;appearance:none;-webkit-appearance:none;height:4px;
  border-radius:2px;background:linear-gradient(90deg,#1d3c5c,#2e6f9e,#79b6d8);
  outline:none;margin:6px 0 4px}
#tide-slider::-webkit-slider-thumb{appearance:none;-webkit-appearance:none;
  width:18px;height:18px;border-radius:50%;background:var(--brass);
  border:2px solid #fff;cursor:pointer;box-shadow:0 2px 6px rgba(0,0,0,.4)}
#tide-slider::-moz-range-thumb{width:18px;height:18px;border-radius:50%;
  background:var(--brass);border:2px solid #fff;cursor:pointer}
.ticks{display:flex;justify-content:space-between;font-size:10px;
  color:rgba(246,244,238,.5);margin-bottom:12px}
.btn{display:inline-flex;align-items:center;gap:7px;font-family:var(--sans);
  font-size:12.5px;padding:7px 14px;border-radius:7px;cursor:pointer;
  border:1px solid rgba(201,162,39,.55);background:transparent;
  color:var(--brass);transition:background .15s,color .15s}
.btn:hover{background:var(--brass);color:var(--abyss)}
.btn:focus-visible{outline:2px solid var(--brass);outline-offset:2px}
.btn.primary{background:var(--brass);color:var(--abyss)}
.btn.primary:hover{background:#ddb843}
#safety-note{margin-top:12px;padding-top:10px;border-top:1px solid rgba(201,162,39,.25);
  font-size:11.5px;line-height:1.8;color:rgba(246,244,238,.72)}
#safety-note b{color:#fff;font-weight:600}

/* 图例(左下·纸片) */
#legend{left:18px;bottom:18px;width:268px;padding:14px 16px;
  max-height:calc(100vh - 210px);overflow-y:auto}
#legend h2{font-family:var(--serif);font-size:15px;letter-spacing:.3em;
  margin:0 0 10px;color:var(--ink);font-weight:700}
.lg-row{display:flex;align-items:center;gap:9px;font-size:11.5px;
  color:#3a4650;line-height:1.2;padding:1.6px 0}
.lg-row img{width:22px;height:22px;flex:none}
.lg-swatch{width:14px;height:14px;border-radius:50%;flex:none;
  border:1.2px solid rgba(23,34,43,.35)}
.qc-row{margin-top:6px;padding-top:6px;border-top:1px dashed #c8d0d6}
.qc-list{display:flex;flex-wrap:wrap;gap:4px}
.qc{font-size:10px;border:1px solid;border-radius:8px;padding:0 5px}

/* 图层开关 */
#layers{left:18px;bottom:calc(18px + 318px);padding:11px 13px;display:flex;
  flex-wrap:wrap;gap:6px;max-width:268px}
.chip{font-size:11.5px;padding:4.5px 11px;border-radius:20px;cursor:pointer;
  border:1px solid rgba(201,162,39,.4);color:rgba(246,244,238,.75);
  background:transparent;transition:all .15s;font-family:var(--sans)}
.chip[aria-pressed="true"]{background:var(--brass);color:var(--abyss);
  border-color:var(--brass);font-weight:600}
.chip:focus-visible{outline:2px solid var(--brass);outline-offset:2px}

/* 罗经花(右下) */
#compass{position:absolute;z-index:5;right:18px;bottom:52px;width:86px;
  height:86px;opacity:.92;filter:drop-shadow(0 6px 16px rgba(4,14,24,.5))}

/* 悬停查询卡 */
#tip{position:absolute;z-index:9;pointer-events:none;display:none;
  background:rgba(10,31,51,.94);border:1px solid rgba(201,162,39,.5);
  border-radius:8px;padding:9px 13px;font-size:11.5px;line-height:1.8;
  color:var(--paper);max-width:230px}
#tip .t-name{font-family:var(--serif);font-size:14px;color:#fff}
#tip .t-kind{color:var(--brass);font-size:10.5px;letter-spacing:.12em}

/* 航标/要素标记(DOM, 灯质动画) */
.mk{position:absolute;top:0;left:0;cursor:pointer;will-change:transform}
.mk img{display:block;width:34px;height:34px;
  filter:drop-shadow(0 2px 4px rgba(0,0,0,.35))}
/* 注记分级: 概览只留图面纹理, 放大后(>=z12)再出名称, 避免注记糊成一团 */
.mk .mk-label{position:absolute;left:40px;top:8px;white-space:nowrap;
  font-size:11px;color:var(--signal);text-shadow:0 0 3px #fff,0 0 6px #fff;
  pointer-events:none;display:none}
body.z-high .mk .mk-label{display:block}
.mk.aid .mk-label{color:#8a0070}
.mk .glow{position:absolute;left:50%;top:50%;width:46px;height:46px;
  margin:-23px 0 0 -23px;border-radius:50%;pointer-events:none;opacity:0;
  display:none}
body.z-high .mk .glow{display:block}
.mk.light .glow{background:radial-gradient(circle,var(--lc) 0%,transparent 68%)}
.mk.drying-awake img{filter:drop-shadow(0 0 7px rgba(224,69,61,.85))
  drop-shadow(0 2px 4px rgba(0,0,0,.35))}

/* 载入编排(唯一入场动效) */
#loader{position:absolute;inset:0;z-index:50;background:var(--abyss);
  display:flex;flex-direction:column;align-items:center;justify-content:center;
  gap:14px;transition:opacity .6s ease,visibility .6s}
#loader.done{opacity:0;visibility:hidden}
#loader .l-title{font-family:var(--serif);font-size:30px;letter-spacing:.12em;
  color:#fff}
#loader .l-sub{font-size:11px;letter-spacing:.4em;color:var(--brass)}
#loader .l-bar{width:180px;height:2px;background:rgba(201,162,39,.25);
  overflow:hidden;border-radius:2px}
#loader .l-bar i{display:block;height:100%;width:40%;background:var(--brass);
  animation:load 1.1s ease-in-out infinite alternate}
@keyframes load{from{transform:translateX(-60%)}to{transform:translateX(220%)}}

@media (max-width:820px){
  #chart-title{max-width:calc(100vw - 36px);padding:13px 16px 11px}
  #chart-title h1{font-size:19px}
  #tide-box{width:216px;padding:12px 14px}
  #tide-box .val{font-size:30px}
  #legend{width:216px}
  #layers{bottom:calc(18px + 268px);max-width:216px}
  .mk .mk-label{display:none}
}
@media (prefers-reduced-motion:reduce){
  #loader .l-bar i{animation:none;width:100%}
}
__QA_CSS__
</style>
</head>
<body>
<div id="loader"><div class="l-sub">GB 12319-2022 海图图式</div>
 <div class="l-title">__TITLE__</div><div class="l-bar"><i></i></div></div>
<div id="map"></div>
<div id="notice">演示图，水深与岸线为公开数据，碍航物与部分航标为演示要素，不得用于航海</div>

<div class="panel" id="chart-title">
  <h1><span>__CHARTNO__</span>__TITLE__</h1>
  <dl class="meta">
    <dt>比例尺</dt><dd>1:__SCALE__</dd>
    <dt>投影</dt><dd>墨卡托 · 2000国家大地坐标系</dd>
    <dt>深度基准</dt><dd>__SOUNDING_DATUM__</dd>
    <dt>高程基准</dt><dd>__HEIGHT_DATUM__</dd>
    <dt>磁差</dt><dd>4°30′西 (2026) · 年差约6′东</dd>
    <dt>资料</dt><dd>GEBCO 2020 / OpenStreetMap(ODbL) / OpenSeaMap</dd>
    <dt>资料精度</dt><dd>__QUALITY_NOTE__</dd>
  </dl>
</div>

<div class="panel" id="tide-box">
  <div class="readout"><div class="val" id="tide-val">2.5</div>
    <div class="unit">米<br>潮高(理论最低潮面起算)</div></div>
  <div class="state" id="tide-state">接近平均海面</div>
  <input type="range" id="tide-slider" min="0" max="4.5" step="0.1" value="2.5"
    aria-label="潮高">
  <div class="ticks"><span>0</span><span>平均高潮 3.8</span><span>4.5 m</span></div>
  <button class="btn primary" id="tide-play">模拟涨落潮</button>
  <div id="safety-note">
    安全水深 <b>__SAFETY__ m</b>(按吃水设定)<br>
    水深不足处已标红, 干出物露出时红光提示。
  </div>
</div>

<div class="panel" id="layers">
  <button class="chip" data-layer="soundings" aria-pressed="true">水深注记</button>
  <button class="chip" data-layer="contours" aria-pressed="true">等深线</button>
  <button class="chip" data-layer="tints" aria-pressed="true">深度分层</button>
  <button class="chip" data-layer="hazards" aria-pressed="true">碍航物</button>
  <button class="chip" data-layer="aids" aria-pressed="true">助航标志</button>
  <button class="chip" data-layer="areas" aria-pressed="true">界线设施</button>
__QA_CHIP__
</div>

__QA_HTML__

<div class="panel paper" id="legend">
  <h2>图例</h2>
  __LEGEND__
</div>

<svg id="compass" viewBox="0 0 100 100" aria-label="罗经花">
  <circle cx="50" cy="50" r="46" fill="rgba(10,31,51,.55)" stroke="#C9A227" stroke-width="1.5"/>
  <circle cx="50" cy="50" r="38" fill="none" stroke="rgba(201,162,39,.5)" stroke-width=".8"/>
  <g stroke="#C9A227" stroke-width="1">
    <line x1="50" y1="8" x2="50" y2="18"/><line x1="50" y1="82" x2="50" y2="92"/>
    <line x1="8" y1="50" x2="18" y2="50"/><line x1="82" y1="50" x2="92" y2="50"/>
  </g>
  <polygon points="50,16 55,50 50,46 45,50" fill="#fff"/>
  <polygon points="50,84 55,50 50,54 45,50" fill="rgba(246,244,238,.6)"/>
  <g transform="rotate(-4.5 50 50)">
    <polygon points="50,18 53,50 50,47 47,50" fill="#C2352C"/>
  </g>
  <text x="50" y="44" text-anchor="middle" font-size="8.5" fill="#C9A227">磁差4°30′W</text>
</svg>

<div id="tip"></div>

<script>
const DATA = __DATA__;
const ICONS = __ICONS__;
const GLYPH_DATA = __GLYPHS__;
const EMPTY_GLYPH = '';
const SAFETY = __SAFETY__;
const BASE_IMG = "__BASEIMG__";     // ArcMap 成图底图(data URL; 空=矢量模式)
const BASE_NOTE = "__BASENOTE__";

function glyphReplacer(url, resourceType) {
  if (resourceType === 'Glyphs') {
    const m = url.match(/glyphs\/(.+?)\/(\d+-\d+)\.pbf/);
    if (m) {
      const key = decodeURIComponent(m[1]) + '/' + m[2] + '.pbf';
      if (GLYPH_DATA[key]) {
        return { url: 'data:application/x-protobuf;base64,' + GLYPH_DATA[key] };
      }
      return { url: 'data:application/x-protobuf;base64,' + EMPTY_GLYPH };
    }
  }
  return { url: url };
}

const map = new maplibregl.Map({
  container: 'map',
  transformRequest: glyphReplacer,
  localIdeographFontFamily: '"Noto Sans CJK SC","PingFang SC","Microsoft YaHei",sans-serif',
  style: {
    version: 8,
    glyphs: 'assets/glyphs/{fontstack}/{range}.pbf',
    sources: {},
    layers: [{id:'bg', type:'background', paint:{'background-color':'#EAF3F8'}}]
  },
  center: [__LONC__, __LATC__],
  zoom: __ZOOM__,
  maxBounds: [[__LONMIN__-0.25, __LATMIN__-0.2], [__LONMAX__+0.25, __LATMAX__+0.2]]
});
map.addControl(new maplibregl.NavigationControl(), 'bottom-right');

/* 注记分级显示: z12 起展开名称与光晕 */
function updateZoomTier(){
  document.body.classList.toggle('z-high', map.getZoom() >= 12);
}
map.on('zoom', updateZoomTier);
map.on('load', updateZoomTier);

/* 灯质动画: 按真实节奏生成关键帧 */
const kfSheet = document.createElement('style');
document.head.appendChild(kfSheet);
function rhythmKeyframes(pattern, group){
  const name = 'rt-' + pattern + '-' + group;
  if (kfSheet.getAttribute('data-' + name)) return name;
  const sheet = kfSheet.sheet;
  let fr = [];
  if (pattern === 'flash') {
    for (let i = 0; i < group; i++) {
      const s = i * (26 / group);
      fr.push(s + '%,' + (s + 26 / group * 0.32) + '%{opacity:1}');
    }
    fr.push('27%,100%{opacity:.12}');
  } else if (pattern === 'occult') {
    fr.push('0%,24%{opacity:1}');
    for (let i = 0; i < group; i++) {
      const s = 26 + i * 6;
      fr.push(s + '%,' + (s + 3) + '%{opacity:.12}');
    }
    fr.push('55%,100%{opacity:1}');
  } else if (pattern === 'iso') {
    fr = ['0%,48%{opacity:1}', '50%,100%{opacity:.12}'];
  } else if (pattern === 'morse') {
    fr = ['0%,9%{opacity:1}', '11%,15%{opacity:.12}', '16%,20%{opacity:1}',
          '22%,100%{opacity:.12}'];
  } else {
    fr = ['0%,100%{opacity:1}'];
  }
  sheet.insertRule('@keyframes ' + name + '{' + fr.join('') + '}',
    sheet.cssRules.length);
  kfSheet.setAttribute('data-' + name, '1');
  return name;
}

/* 要素标记 */
const markers = [];
function makeMarker(f, group){
  const p = f.properties;
  const el = document.createElement('div');
  el.className = 'mk ' + group + (p.light ? ' light' : '');
  const ic = ICONS[p.icon] || ICONS['ic_anchor'];
  const img = document.createElement('img');
  img.src = 'data:image/png;base64,' + ic[1];
  img.width = ic[0]; img.height = ic[0];
  el.appendChild(img);
  if (p.label) {
    const lb = document.createElement('div');
    lb.className = 'mk-label';
    lb.textContent = p.label;
    el.appendChild(lb);
  }
  if (p.light) {
    const glow = document.createElement('div');
    glow.className = 'glow';
    el.appendChild(glow);
    const name = rhythmKeyframes(p.light.type, p.light.group);
    const anim = name + ' ' + (p.light.period || 6) + 's linear infinite';
    img.style.animation = anim;
    glow.style.animation = anim;
    glow.style.setProperty('--lc', p.light.color);
    el.style.setProperty('--lc', p.light.color);
  }
  el.addEventListener('mousemove', (e) => showTip(e, p));
  el.addEventListener('mouseleave', hideTip);
  const marker = new maplibregl.Marker({ element: el })
    .setLngLat(f.geometry.coordinates).addTo(map);
  markers.push({ marker, el, p, group });
}

function showTip(e, p){
  const tip = document.getElementById('tip');
  let rows = '';
  if (p.light_note) rows += '<div>灯质 ' + p.light_note + '</div>';
  if (p.light && p.light.period) rows += '<div>周期 ' + p.light.period + ' 秒</div>';
  if (p.depth != null) rows += '<div>水深 ' + p.depth + ' m</div>';
  if (p.drying_height != null || p.drying != null)
    rows += '<div>干出高度 ' + (p.drying_height != null ? p.drying_height : p.drying) + ' m</div>';
  if (p.height != null) rows += '<div>高程 ' + p.height + ' m</div>';
  if (p.source) rows += '<div style="opacity:.55">' + p.source + '</div>';
  tip.innerHTML = '<div class="t-kind">' + p.kind + '</div>' +
    (p.label ? '<div class="t-name">' + p.label + '</div>' : '') + rows;
  tip.style.display = 'block';
  tip.style.left = Math.min(e.clientX + 16, innerWidth - 250) + 'px';
  tip.style.top = (e.clientY + 12) + 'px';
}
function hideTip(){ document.getElementById('tip').style.display = 'none'; }

/* 潮汐引擎 */
const tideSlider = document.getElementById('tide-slider');
const tideVal = document.getElementById('tide-val');
const tideState = document.getElementById('tide-state');
const MSL = 2.5;
function setTide(t){
  tideVal.textContent = t.toFixed(1);
  tideState.textContent =
    t > MSL + 0.6 ? '高潮位，涨潮中' :
    t < MSL - 0.6 ? '低潮位，落潮中' : '接近平均海面';
  const expr = ['case', ['<', ['+', ['get','depth'], t], SAFETY],
    '#C2352C', '#14304A'];
  map.setPaintProperty('snd-label', 'text-color', expr);
  map.setPaintProperty('snd-dot', 'circle-color', expr);
  for (const m of markers) {
    const h = m.p.drying_height != null ? m.p.drying_height : m.p.drying;
    if (h != null) m.el.classList.toggle('drying-awake', t < Number(h));
  }
}
tideSlider.addEventListener('input', () => setTide(parseFloat(tideSlider.value)));

let tideAnim = null;
document.getElementById('tide-play').addEventListener('click', function(){
  if (tideAnim) {
    cancelAnimationFrame(tideAnim); tideAnim = null;
    this.textContent = '模拟涨落潮'; this.classList.add('primary');
    return;
  }
  this.textContent = '停止模拟'; this.classList.remove('primary');
  const t0 = performance.now();
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const period = reduce ? 1e9 : 26000;
  const step = (now) => {
    const phase = (now - t0) / period * Math.PI * 2;
    const t = 2.25 + 2.25 * Math.sin(phase - Math.PI / 2);
    tideSlider.value = t.toFixed(1);
    setTide(t);
    tideAnim = requestAnimationFrame(step);
  };
  tideAnim = requestAnimationFrame(step);
});

__QA_JS__

/* 图层开关 */
const togglers = {
  soundings: (on) => ['snd-dot','snd-label'].forEach(
    id => map.setLayoutProperty(id, 'visibility', on ? 'visible' : 'none')),
  contours: (on) => ['contour','contour-safe','contour-label'].forEach(
    id => map.setLayoutProperty(id, 'visibility', on ? 'visible' : 'none')),
  tints: (on) => map.setLayoutProperty('tint', 'visibility', on ? 'visible' : 'none'),
  areas: (on) => ['areas','lines','line-label','area-label','grat'].forEach(
    id => map.setLayoutProperty(id, 'visibility', on ? 'visible' : 'none')),
  hazards: (on) => markers.filter(m => m.group === 'haz').forEach(
    m => m.el.style.display = on ? '' : 'none'),
  aids: (on) => markers.filter(m => m.group === 'aid').forEach(
    m => m.el.style.display = on ? '' : 'none'),
  qa: (on) => {
    document.getElementById('qa-panel').style.display = on ? '' : 'none';
    ['qa-land-soundings','qa-invalid-rings'].forEach(id => {
      if (map.getLayer(id)) map.setLayoutProperty(id, 'visibility',
        on ? 'visible' : 'none');
    });
  }
};
document.querySelectorAll('.chip').forEach(chip => {
  chip.addEventListener('click', () => {
    const on = chip.getAttribute('aria-pressed') !== 'true';
    chip.setAttribute('aria-pressed', String(on));
    togglers[chip.dataset.layer](on);
  });
});

/* 图例符号 */
document.querySelectorAll('#legend img[data-icon]').forEach(img => {
  const ic = ICONS[img.dataset.icon];
  img.src = 'data:image/png;base64,' + ic[1];
});

/* 图层开关贴着图例上沿排, 图例行数变化时自动让位 */
(function () {
  const lg = document.getElementById('legend'), ly = document.getElementById('layers');
  if (!lg || !ly) return;
  const place = () => { ly.style.bottom = (lg.offsetHeight + 30) + 'px'; };
  place();
  window.addEventListener('resize', place);
})();

map.on('load', () => {
  try {
  const add = (id, data) => map.addSource(id, { type:'geojson', data });
  for (const k of Object.keys(DATA)) add(k, DATA[k]);
  if (QA) for (const k of Object.keys(QA)) add(k, QA[k]);

  // —— ArcMap 成图底图模式: 专业图面来自 ArcGIS, 动态要素矢量叠加 ——
  if (BASE_IMG) {
    map.addSource('basemap', { type: 'image', url: BASE_IMG,
      coordinates: [[__LONMIN__, __LATMIN__], [__LONMAX__, __LATMIN__],
                    [__LONMAX__, __LATMAX__], [__LONMIN__, __LATMAX__]] });
    map.addLayer({ id: 'basemap', type: 'raster', source: 'basemap',
      paint: { 'raster-resampling': 'linear' } });
    if (BASE_NOTE) {
      const t = document.querySelector('#chart-title .meta');
      const dt = document.createElement('dt'); dt.textContent = '底图';
      const dd = document.createElement('dd'); dd.textContent = BASE_NOTE;
      t.appendChild(dt); t.appendChild(dd);
    }
  }

  map.addLayer({id:'water-fill', type:'fill', source:'water',
    paint:{'fill-color':'#DCEBF4'}});
  map.addLayer({id:'tint', type:'fill', source:'tints',
    paint:{'fill-color':['match',['get','band'],
      1,'#A9CFE4',2,'#C3DDEE',3,'#DAEAF3',4,'#EDF4F8','#FFFFFF']}});
  map.addLayer({id:'land-fill', type:'fill', source:'land',
    paint:{'fill-color':'#F2E8D5'}});
  map.addLayer({id:'coast-line', type:'line', source:'land',
    paint:{'line-color':'#1A1A1A','line-width':1.1}});
  map.addLayer({id:'grat', type:'line', source:'graticule',
    paint:{'line-color':'#8aa0b0','line-width':0.6,'line-dasharray':[1,3]}});
  map.addLayer({id:'contour', type:'line', source:'contours',
    filter:['==',['get','safety'],false],
    paint:{'line-color':'#9C6B3F','line-width':0.8}});
  map.addLayer({id:'contour-safe', type:'line', source:'contours',
    filter:['==',['get','safety'],true],
    paint:{'line-color':'#0050A0','line-width':2}});
  map.addLayer({id:'contour-label', type:'symbol', source:'contours',
    layout:{'text-field':['to-string',['get','level']],
      'text-font':['Open Sans Regular'],'text-size':10,
      'symbol-placement':'line','symbol-spacing':180},
    paint:{'text-color':'#0050A0','text-halo-color':'rgba(255,255,255,0.8)',
      'text-halo-width':1.2}});
  map.addLayer({id:'areas', type:'line', source:'areas',
    paint:{'line-color':'#B00080','line-width':1.4,'line-dasharray':[3,2]}});
  map.addLayer({id:'lines', type:'line', source:'lines',
    paint:{'line-color':'#333','line-width':1.8}});
  map.addLayer({id:'line-label', type:'symbol', source:'lines',
    layout:{'text-field':['get','label'],'text-font':['Open Sans Regular'],
      'text-size':11,'symbol-placement':'line'},
    paint:{'text-color':'#333','text-halo-color':'rgba(255,255,255,0.85)',
      'text-halo-width':1.5}});
  map.addLayer({id:'snd-dot', type:'circle', source:'soundings',
    minzoom:9.5,
    paint:{'circle-radius':1.6,'circle-color':'#14304A','circle-opacity':0.65}});
  map.addLayer({id:'snd-label', type:'symbol', source:'soundings',
    minzoom:10.5,
    layout:{'text-field':['to-string',['get','depth']],
      'text-font':['Open Sans Regular'],
      'text-size':['interpolate',['linear'],['zoom'],10.5,8.5,12,10.5],
      'text-padding':1.5},
    paint:{'text-color':'#14304A','text-halo-color':'rgba(255,255,255,0.8)',
      'text-halo-width':1.4}});
  map.addLayer({id:'area-label', type:'symbol', source:'areas',
    layout:{'text-field':['get','label'],'text-font':['Open Sans Regular'],
      'text-size':11.5},
    paint:{'text-color':'#7a0066','text-halo-color':'rgba(255,255,255,0.85)',
      'text-halo-width':1.5}});

  // 底图模式: 矢量底图层让位给 ArcMap 影像(图面以 ArcGIS 为准)
  if (BASE_IMG) {
    ['water-fill','tint','land-fill','coast-line','grat','contour','contour-safe',
     'contour-label','areas','lines','line-label','area-label'].forEach(
      id => map.setLayoutProperty(id, 'visibility', 'none'));
    ['tints','contours','areas'].forEach(k => {
      const chip = document.querySelector('.chip[data-layer="' + k + '"]');
      if (chip) chip.style.display = 'none';
    });
  }

  // 验收层: 默认隐藏, 点"验收模式"才显示
  map.addLayer({id:'qa-land-soundings', type:'circle',
    source:'qa_land_soundings',
    paint:{'circle-radius':7, 'circle-color':'#E02424',
      'circle-stroke-width':2, 'circle-stroke-color':'#fff'}});
  map.addLayer({id:'qa-invalid-rings', type:'line',
    source:'qa_invalid_rings',
    paint:{'line-color':'#E02424', 'line-width':3, 'line-dasharray':[2,1]}});
  ['qa-land-soundings','qa-invalid-rings'].forEach(id =>
    map.setLayoutProperty(id, 'visibility', 'none'));

  DATA.hazards.features.forEach(f => makeMarker(f, 'haz'));
  DATA.aids.features.forEach(f => makeMarker(f, 'aid'));
  setTide(parseFloat(tideSlider.value));
} catch (e) { console.error('load handler:', e); }
finally {
  requestAnimationFrame(() =>
    setTimeout(() => document.getElementById('loader').classList.add('done'), 350));
}
});
</script>
</body>
</html>"""


def main():
    model = json.load(open(os.path.join(config.DATA_DIR, "features.json"),
                           encoding="utf-8"))
    data = build_layers(model)
    icons = render_icons()
    b, ch = config.BBOX, config.CHART
    present = legend_mod.present_types(
        model["aids"] + model.get("derived", []) + model.get("demo", []))
    dq = model.get("meta", {}).get("data_quality")
    qa_overlay, qa_issues, qa_summary = qa_mod.build(model)
    legend_html = legend_mod.web_rows(present, ch["safety_depth_m"])
    if dq:
        legend_html += "\n  " + conf_mod.legend_html(dq)

    assets = os.path.join(config.OUTPUT_DIR, "assets")
    ml_js = open(os.path.join(assets, "maplibre-gl.js"), encoding="utf-8").read()
    ml_js = ml_js.replace("</script", "<\\/script")
    ml_css = open(os.path.join(assets, "maplibre-gl.css"), encoding="utf-8").read()
    ml_css = ml_css.replace("</style", "<\\/style")
    glyphs = {}
    gdir = os.path.join(assets, "glyphs", "Open Sans Regular")
    for fname in sorted(os.listdir(gdir)):
        if fname.endswith(".pbf"):
            glyphs[f"Open Sans Regular/{fname}"] = base64.b64encode(
                open(os.path.join(gdir, fname), "rb").read()).decode()

    html = (HTML
            .replace("__QA_CSS__", qa_mod.QA_CSS)
            .replace("__QA_CHIP__", qa_mod.QA_CHIP)
            .replace("__QA_HTML__", qa_mod.QA_HTML)
            .replace("__QA_JS__", qa_mod.QA_JS)
            .replace("__QA_DATA__", json.dumps(qa_overlay, ensure_ascii=False))
            .replace("__QA_ISSUES__", json.dumps(qa_issues, ensure_ascii=False))
            .replace("__ML_JS__", ml_js)
            .replace("__ML_CSS__", ml_css)
            .replace("__GLYPHS__", json.dumps(glyphs))
            .replace("__TITLE__", ch["title"])
            .replace("__CHARTNO__", ch["chart_no"])
            .replace("__LEGEND__", legend_html)
            .replace("__SCALE__", f"{ch['scale_denom']:,}")
            .replace("__SOUNDING_DATUM__", ch["sounding_datum"])
            .replace("__HEIGHT_DATUM__", ch["height_datum"])
            .replace("__QUALITY_NOTE__", (dq or {}).get(
                "note", "GEBCO 450 m 网格, 仅供演示"))
            .replace("__SAFETY__", str(ch["safety_depth_m"]))
            .replace("__LONC__", str((b["lon_min"] + b["lon_max"]) / 2))
            .replace("__LATC__", str((b["lat_min"] + b["lat_max"]) / 2))
            .replace("__ZOOM__", "11.5")
            .replace("__LONMIN__", str(b["lon_min"]))
            .replace("__LONMAX__", str(b["lon_max"]))
            .replace("__LATMIN__", str(b["lat_min"]))
            .replace("__LATMAX__", str(b["lat_max"]))
            .replace("__ICONS__", json.dumps(icons))
            .replace("__DATA__", json.dumps(data, ensure_ascii=False)))
    # —— ArcMap 成图底图(阶段⑦产出): 存在且图幅一致才启用"底图模式" ——
    base_png = os.path.join(config.OUTPUT_DIR, "arcgis", "ArcMap底图.png")
    base_ok = False
    if os.path.exists(base_png):
        meta_p = base_png + ".meta.json"
        try:
            meta = json.load(open(meta_p, encoding="utf-8"))
            base_ok = meta.get("bbox") == config.BBOX
            if not base_ok:
                print("[webmap] 底图与当前图幅不符, 回退矢量模式")
        except Exception:  # noqa: BLE001
            print("[webmap] 底图缺元数据(无法验图幅), 回退矢量模式")
    if base_ok:
        base_b64 = base64.b64encode(open(base_png, "rb").read()).decode()
        base_img = "data:image/png;base64," + base_b64
        if os.path.exists(base_png + ".preview"):
            base_note = "预览模拟底图(待 ArcMap 生成正式底图)"
        else:
            base_note = "ArcMap 成图(动态要素为矢量叠加)"
        mode = "ArcMap底图模式"
    else:
        base_img = ""
        base_note = ""
        mode = "矢量模式"
    html = html.replace("__BASEIMG__", base_img).replace(
        "__BASENOTE__", base_note)

    out = os.path.join(config.OUTPUT_DIR, "webmap.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)
    n_lights = sum(1 for x in data["aids"]["features"] + data["hazards"]["features"]
                   if x["properties"].get("light"))
    print(f"[webmap] v3 夜航舰桥 [{mode}] {out}  "
          f"({os.path.getsize(out) // 1024} KB, 图标 {len(icons)} 枚, "
          f"灯质 {n_lights} 处, 设色 {len(data['tints']['features'])} 面)")


if __name__ == "__main__":
    main()
