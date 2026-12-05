# -*- coding: utf-8 -*-
"""
工作流阶段⑥: 交互式网页海图 (MapLibre GL JS) v2
============================================
输出: output/webmap.html —— 完全自包含的单文件电子海图
      (MapLibre 库/样式/字形/数据/符号全部内嵌, file:// 双击即可打开, 无需服务器)

v2 改进(针对"纯色圆点、没有海图"问题):
  1. 深度分层设色 —— 与静态图一致的蓝色分层(网格等值面多边形)
  2. GB 12319 真符号 —— 用 gb12319.py 符号库渲染成位图图标(礁石/沉船/灯塔/浮标…)
  3. 中文注记 —— localIdeographFontFamily 本地字形渲染(数字/拉丁用自托管 Open Sans 字形)
  4. 资源自托管 —— maplibre-gl.js/css + 字形 PBF 均在 output/assets/, 不依赖境外 CDN

制图表达遵循 maplibre-cartography 技能: 浅底图深字+白半透光晕、图层顺序底→陆→线→点→注记。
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

LEVELS = [-500, 0, 2, 5, 10, 20, 500]
BAND_COLORS = {1: "#A9CFE4", 2: "#C3DDEE", 3: "#DAEAF3",
               4: "#EDF4F8", 5: "#FFFFFF"}


# ===================================================== 分层设色多边形
def tint_features(grid):
    """GEBCO 网格 -> 等值面分层多边形(与静态图同一算法)。"""
    lats = grid["lats"]
    lons = grid["lons"]
    Z = np.array(grid["z"])          # 水深为正, 陆地为负
    X, Y = np.meshgrid(lons, lats)
    fig, ax = plt.subplots()
    cs = ax.contourf(X, Y, Z, levels=LEVELS)
    feats = []
    for bi in range(1, 6):           # 0 号层是陆地, 交给陆地图层
        segs = cs.allsegs[bi]
        kinds_arr = cs.allkinds[bi]
        for seg, kinds in zip(segs, kinds_arr):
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
    """图标画布: 1 单位 = 1 毫米。"""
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
]


def render_icons(px=48, mm=8.0):
    """符号库 -> RGBA 位图(底透明), 返回 {icon_id: [px, base64]}。"""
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
        fig.patch.set_visible(False)          # 画布背景透明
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
        out[name] = [px, base64.b64encode(buf.tobytes()).decode()]
    return out


# ===================================================== 要素收集
ICON_FOR_TYPE = {
    "rock_exposed": "ic_rock_exposed", "rock_drying": "ic_rock_drying",
    "rock_awash": "ic_rock_awash", "rock_covered": "ic_rock_covered",
    "wreck_dangerous": "ic_wreck_danger", "wreck_known_depth": "ic_wreck_depth",
    "wreck_superstructure": "ic_wreck_super", "lighthouse": "ic_lighthouse",
    "beacon": "ic_beacon", "beacon_special": "ic_buoy_special",
    "virtual_aton": "ic_virtual",
}


def _sanitize(txt):
    """注记字符集检查: 本地字形只覆盖 CJK, 全角标点换成半角。"""
    trans = {ord(a): b for a, b in zip(
        "（）【】，。：；！？“”‘’—",
        "()[],.:;!?\"\"''-")}
    return (txt or "").translate(trans)


def build_layers(model):
    feats = model["aids"] + model["demo"]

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
        if t in ("lighthouse", "beacon", "beacon_special"):
            ch_ = a.get("light_character", "")
            grp = a.get("light_group")
            per = a.get("light_period")
            sfx = f"{per}s" if per else ""
            label = f"{label} {ch_}{'(' + grp + ')' if grp else ''}{sfx}".strip()
        if t == "rock_drying":
            label = f"{label} 干出{a.get('drying_height', '')}m"
        if t == "dredged_channel":
            label = f"{label} {a.get('dredged_depth', '')}m"
        icon = ICON_FOR_TYPE.get(t)
        if t == "buoy_lateral":
            icon = ("ic_buoy_port" if a.get("side") == "port"
                    else "ic_buoy_star")
        return {"type": t, "label": _sanitize(label),
                "icon": icon or "ic_anchor"}

    land, lines, areas, hazards, aids = [], [], [], [], []
    for r in model["rings"]:
        ring = r["ring"] + [r["ring"][0]]
        land.append({"type": "Feature",
                     "geometry": {"type": "Polygon", "coordinates": [ring]},
                     "properties": {"kind": r["kind"]}})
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
        elif t in ("pipeline", "dredged_channel", "separation_zone"):
            lines.append(ft)
        elif t in ("wind_farm", "restricted_area", "anchorage"):
            areas.append(ft)

    # 锚地锚符号(线中点)
    for f in feats:
        if f["type"] == "anchorage":
            c = f["geom"]["coords"][len(f["geom"]["coords"]) // 2]
            aids.append({"type": "Feature",
                         "geometry": {"type": "Point", "coordinates": c},
                         "properties": {"type": "anchorage_pt", "label": "",
                                        "icon": "ic_anchor"}})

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
    return {"tints": gj(tints), "land": gj(land), "contours": gj(contours),
            "lines": gj(lines), "areas": gj(areas), "hazards": gj(hazards),
            "aids": gj(aids), "soundings": gj(snd), "graticule": gj(grat)}


# ===================================================== HTML 模板
HTML = r"""<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__ · 交互式海图</title>
<script>__ML_JS__</script>
<style>__ML_CSS__</style>
<style>
  html,body{margin:0;height:100%;font-family:"Noto Sans CJK SC","PingFang SC","Microsoft YaHei",sans-serif}
  #map{position:absolute;inset:0}
  .panel{position:absolute;background:rgba(255,255,255,.92);border:1px solid #444;
    border-radius:6px;padding:10px 14px;font-size:12.5px;line-height:1.7;
    box-shadow:0 2px 8px rgba(0,0,0,.18);z-index:5}
  #title{top:12px;left:12px;max-width:330px}
  #title h1{font-size:17px;margin:0 0 4px}
  #legend{bottom:34px;left:12px;max-width:330px}
  #legend .it{display:flex;align-items:center;gap:8px;margin:2px 0}
  #legend .sq{width:13px;height:13px;border-radius:50%;flex:none;border:1.4px solid #333}
  #warn{top:12px;right:12px;background:#fff3cd;border-color:#b8860b;max-width:230px}
  .attr{position:absolute;bottom:6px;right:12px;font-size:11px;color:#555;z-index:5;
    background:rgba(255,255,255,.75);padding:2px 8px;border-radius:4px}
</style>
</head>
<body>
<div id="map"></div>
<div id="title" class="panel">
  <h1>__TITLE__</h1>
  <div>图号 __CHARTNO__ · 比例尺 1:__SCALE__ · __EDITION__</div>
  <div>深度基准面: __SOUNDING_DATUM__ · 高程基准面: __HEIGHT_DATUM__</div>
  <div>投影: 墨卡托 · __CRS__</div>
</div>
<div id="warn" class="panel">
  <b>⚠ 演示图</b><br>水深/岸线为公开数据(GEBCO/OSM)，
  碍航物与部分航标为演示要素。<b>不得用于航海！</b>
</div>
<div id="legend" class="panel">
  <b>图例</b>
  <div class="it"><span class="sq" style="background:#A9CFE4"></span>深度分层: 0-2 / 2-5 / 5-10 / 10-20 / &gt;20 m</div>
  <div class="it">★ 红色星号: 礁石 · 红/灰色船形: 沉船 · 黑色塔形: 灯塔/灯桩</div>
  <div class="it"><span class="sq" style="background:#D40000"></span>左侧标(红) <span class="sq" style="background:#00A650"></span>右侧标(绿) <span class="sq" style="background:#F2C300"></span>专用标(黄)</div>
  <div class="it"><span class="sq" style="background:#B00080"></span>虚拟航标/禁锚区 · 棕线: 等深线 · 蓝粗线: 安全等深线(__SAFETY__m)</div>
</div>
<div class="attr">© OpenStreetMap contributors (ODbL) · GEBCO 2020 · OpenSeaMap
 · GB 12319-2022 图式 · AI 海图制图工作流</div>
<script>
const DATA = __DATA__;
const ICONS = __ICONS__;
const GLYPH_DATA = __GLYPHS__;
// 字形内嵌: 把 assets/glyphs/... 的请求改写为 data: URL(单文件离线可用)
function glyphReplacer(url, resourceType) {
  if (resourceType === 'Glyphs') {
    const m = url.match(/glyphs\/(.+?)\/(\d+-\d+)\.pbf/);
    if (m) {
      const key = decodeURIComponent(m[1]) + '/' + m[2] + '.pbf';
      if (GLYPH_DATA[key]) {
        return { url: 'data:application/x-protobuf;base64,' + GLYPH_DATA[key] };
      }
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
map.addControl(new maplibregl.NavigationControl());
map.on('load', () => {
  // —— 注册 GB 12319 符号图标(位图直注, 零外部依赖) ——
  for (const [id, [w, b64]] of Object.entries(ICONS)) {
    const bin = atob(b64);
    const data = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) data[i] = bin.charCodeAt(i);
    map.addImage(id, {width: w, height: w, data});
  }
  const add = (id, data) => map.addSource(id, {type:'geojson', data});
  for (const k of Object.keys(DATA)) add(k, DATA[k]);

  // —— 图层顺序: 分层设色->陆地->等深线->线/面->点符号->注记 ——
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

  // —— GB 12319 符号 + 注记(危险物/航标符号强制显示, 注记可避让) ——
  map.addLayer({id:'haz-sym', type:'symbol', source:'hazards',
    layout:{'icon-image':['get','icon'],'icon-size':0.72,
      'icon-allow-overlap':true,'text-field':['get','label'],
      'text-font':['Open Sans Regular'],'text-size':11,
      'text-offset':[0,1.0],'text-anchor':'top','text-optional':true,
      'text-allow-overlap':false},
    paint:{'text-color':'#B00000','text-halo-color':'rgba(255,255,255,0.85)',
      'text-halo-width':1.5}});
  map.addLayer({id:'aid-sym', type:'symbol', source:'aids',
    layout:{'icon-image':['get','icon'],'icon-size':0.72,
      'icon-allow-overlap':true,'text-field':['get','label'],
      'text-font':['Open Sans Regular'],'text-size':11,
      'text-offset':[0.95,0],'text-anchor':'left','text-optional':true,
      'text-allow-overlap':false},
    paint:{'text-color':'#B00080','text-halo-color':'rgba(255,255,255,0.85)',
      'text-halo-width':1.5}});
  map.addLayer({id:'snd-dot', type:'circle', source:'soundings',
    minzoom:9.5,
    paint:{'circle-radius':1.6,'circle-color':'#14304A','circle-opacity':0.65}});
  map.addLayer({id:'snd-label', type:'symbol', source:'soundings',
    minzoom:10,
    layout:{'text-field':['to-string',['get','depth']],
      'text-font':['Open Sans Regular'],'text-size':10,
      'text-padding':1.5},
    paint:{'text-color':'#14304A','text-halo-color':'rgba(255,255,255,0.8)',
      'text-halo-width':1.4}});

  map.addLayer({id:'area-label', type:'symbol', source:'areas',
    layout:{'text-field':['get','label'],'text-font':['Open Sans Regular'],
      'text-size':11.5},
    paint:{'text-color':'#7a0066','text-halo-color':'rgba(255,255,255,0.85)',
      'text-halo-width':1.5}});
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

    # —— 单文件化: 内嵌 maplibre 库/样式/字形, file:// 双击即可打开 ——
    assets = os.path.join(config.OUTPUT_DIR, "assets")
    ml_js = open(os.path.join(assets, "maplibre-gl.js"), encoding="utf-8").read()
    ml_js = ml_js.replace("</script", "<\\/script")      # 防御性转义
    ml_css = open(os.path.join(assets, "maplibre-gl.css"), encoding="utf-8").read()
    ml_css = ml_css.replace("</style", "<\\/style")
    glyphs = {}
    gdir = os.path.join(assets, "glyphs", "Open Sans Regular")
    for fname in sorted(os.listdir(gdir)):
        if fname.endswith(".pbf"):
            glyphs[f"Open Sans Regular/{fname}"] = base64.b64encode(
                open(os.path.join(gdir, fname), "rb").read()).decode()

    html = (HTML
            .replace("__ML_JS__", ml_js)
            .replace("__ML_CSS__", ml_css)
            .replace("__GLYPHS__", json.dumps(glyphs))
            .replace("__TITLE__", ch["title"])
            .replace("__CHARTNO__", ch["chart_no"])
            .replace("__SCALE__", f"{ch['scale_denom']:,}")
            .replace("__EDITION__", ch["edition"])
            .replace("__SOUNDING_DATUM__", ch["sounding_datum"])
            .replace("__HEIGHT_DATUM__", ch["height_datum"])
            .replace("__CRS__", ch["crs_note"])
            .replace("__SAFETY__", str(ch["safety_depth_m"]))
            .replace("__LONC__", str((b["lon_min"] + b["lon_max"]) / 2))
            .replace("__LATC__", str((b["lat_min"] + b["lat_max"]) / 2))
            .replace("__ZOOM__", "11.3")
            .replace("__LONMIN__", str(b["lon_min"]))
            .replace("__LONMAX__", str(b["lon_max"]))
            .replace("__LATMIN__", str(b["lat_min"]))
            .replace("__LATMAX__", str(b["lat_max"]))
            .replace("__ICONS__", json.dumps(icons))
            .replace("__DATA__", json.dumps(data, ensure_ascii=False)))
    out = os.path.join(config.OUTPUT_DIR, "webmap.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"[webmap] v2 {out}  ({os.path.getsize(out) // 1024} KB, "
          f"图标 {len(icons)} 枚, 设色多边形 "
          f"{len(data['tints']['features'])})")


if __name__ == "__main__":
    main()
