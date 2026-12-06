# -*- coding: utf-8 -*-
"""
工作流阶段⑦: ArcGIS 联动桥 (智能制图 -> ArcGIS 生产)
====================================================
输出 output/arcgis/ 数据包, 供 ArcGIS 一键成图:
  shp/*.shp        Shapefile —— ArcMap(ArcGIS Desktop) 的主输入格式
  海图数据.gpkg    GeoPackage 多图层 —— ArcGIS Pro / QGIS / 其他 GIS 用
  海图数据.gdb     File Geodatabase(如 GDAL 支持写入则生成)
  symbols/*.png    GB 12319 符号图元(与网页海图同一套, 作图片标记符号)
  罗经花.png       图廓整饰元素
  lyr/             ArcMap .lyr 符号模板目录(一次性手工保存, 之后自动套用)
  制图建议.json     ★ 智能制图决策书: 图层顺序/符号映射/标注规则/质检摘要
                   —— 这是"AI 智能制图层"交给 ArcGIS 的作业指导

分工哲学:
  AI 智能制图 = 数据获取/要素建模/质检/制图决策(本脚本与上游阶段)
  ArcGIS 生产 = 符号应用/图廓整饰/专业出图/发布
               (arcgis/make_chart_arcmap.py —— ArcMap 版, arcpy.mapping)
               (arcgis/make_chart_pro.py   —— ArcGIS Pro 版, arcpy.mp, 备用)
"""
import json
import os
import sys

import geopandas as gpd
import pandas as pd
from shapely.geometry import LineString, Point, Polygon

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config

try:
    from make_webmap import render_icons
except Exception:  # pragma: no cover
    render_icons = None

OUT_DIR = os.path.join(config.OUTPUT_DIR, "arcgis")
SYM_DIR = os.path.join(OUT_DIR, "symbols")
BMP_DIR = os.path.join(OUT_DIR, "symbols_bmp")
SHP_DIR = os.path.join(OUT_DIR, "shp")

CRS = "EPSG:4326"

# 空图层占位用的几何类型(shapefile 必须声明, 否则 ArcMap 认不出)
_GEOM_TYPE = {"hazards": "Point", "aids": "Point", "notes": "Point",
              "lines": "LineString", "areas": "Polygon"}


def _write_empty_shp(path, geom_type):
    """写一个只有表结构、0 个要素的 shapefile, 供 mxd 断链兜底。"""
    import fiona
    if os.path.exists(path):
        os.remove(path)
    schema = {"geometry": geom_type,
              "properties": {"gb_type": "str:40", "gb_class": "str:80",
                             "layer": "str:20"}}
    with fiona.open(path, "w", driver="ESRI Shapefile",
                    schema=schema, crs=CRS) as dst:
        pass

# 要素属性扁平化字段(<=10 字符, shapefile 兼容)
FLAT_KEYS = [("name", "name"), ("light_character", "light_char"),
             ("light_period", "light_per"), ("light_colour", "light_col"),
             ("depth", "depth_m"), ("drying_height", "dry_h"),
             ("drying", "dry_h"), ("height", "height_m"), ("range", "range_m"),
             ("dredged_depth", "dredged_m"), ("note", "note"),
             ("code", "bot_code")]


def flat_attrs(a):
    out = {}
    for src, dst in FLAT_KEYS:
        if a.get(src) is not None and dst not in out:
            out[dst] = a[src]
    return out


def collect_layers(model):
    """统一要素模型 -> ArcGIS 图层字典(含属性表)。
    几何类型严格分层(shapefile 不允许混合): 点/线/面各归各层。"""
    keys = ("hazards", "aids", "notes", "lines", "areas")
    rows = {k: [] for k in keys}
    geoms = {k: [] for k in keys}
    for f in model["aids"] + model.get("derived", []) + model["demo"]:
        t = f["type"]
        g = f["geom"]
        if t in ("rock_exposed", "rock_drying", "rock_awash", "rock_covered",
                 "wreck_dangerous", "wreck_known_depth", "wreck_superstructure"):
            key = "hazards"
        elif t in ("lighthouse", "beacon", "buoy_lateral", "beacon_special",
                   "virtual_aton"):
            key = "aids"
        elif t in ("bottom_sample", "height_point"):
            key = "notes"
        elif t in ("pipeline", "dredged_channel", "separation_zone",
                   "anchorage", "deep_channel"):
            key = "lines"
        else:
            key = "areas"
        # shapefile 图层几何类型必须单一: 以实际几何为准兜底归类
        if g["kind"] == "line":
            key = "lines"
        elif g["kind"] == "polygon":
            key = "areas"
        elif key not in ("hazards", "aids", "notes"):
            key = "notes"          # 未分类点要素
        row = {"gb_type": t, "gb_class": f.get("source", ""), "layer": key}
        row.update(flat_attrs(f.get("attrs", {})))
        if g["kind"] == "point":
            geom = Point(g["coords"])
        elif g["kind"] == "line":
            geom = LineString(g["coords"])
        else:
            ring = g["coords"] + [g["coords"][0]]
            geom = Polygon(ring)
        rows[key].append(row)
        geoms[key].append(geom)

    out = {}
    for key in rows:
        if rows[key]:
            out[key] = gpd.GeoDataFrame(rows[key], geometry=geoms[key],
                                        crs=CRS)
    # 制图建议.json 与 mxd 的图层清单是固定的 5 个基础图层。某类要素本图为空
    # (如群岛图幅里没有碍航物/锚地/底质注记)时也要落一个空 shp 占位, 否则
    # ArcMap 打开就是断链图层(整层空白), G20 也会判交付包不连通。
    for key in keys:
        if key not in out:
            out[key] = gpd.GeoDataFrame(
                {"gb_type": pd.Series(dtype="object"),
                 "gb_class": pd.Series(dtype="object"),
                 "layer": pd.Series(dtype="object")},
                geometry=gpd.GeoSeries([], crs=CRS), crs=CRS)

    # 水深点
    snd = model["soundings"]
    out["soundings"] = gpd.GeoDataFrame(
        [{"depth_m": s["depth"], "reliable": s["reliable"],
          "special": bool(s.get("special")), "gb_type": "sounding"}
         for s in snd],
        geometry=[Point(s["lon"], s["lat"]) for s in snd], crs=CRS)

    # 等深线
    crows, cgeoms = [], []
    for c in model["contours"]:
        for path in c["paths"]:
            if len(path) < 2:
                continue
            crows.append({"level_m": c["level"],
                          "is_safety": c["level"] == config.CHART["safety_depth_m"],
                          "gb_type": "contour"})
            cgeoms.append(LineString(path))
    out["contours"] = gpd.GeoDataFrame(crows, geometry=cgeoms, crs=CRS)

    # 岸线(线化)
    corows, cogeoms = [], []
    for r in model["rings"]:
        ring = r["ring"] + [r["ring"][0]]
        corows.append({"kind": r["kind"], "gb_type": "coast_ring"})
        cogeoms.append(LineString(ring))
    out["coastline"] = gpd.GeoDataFrame(corows, geometry=cogeoms, crs=CRS)

    # 基础面: 海域与陆地必须互补、互不重叠
    # ------------------------------------------------------------------
    # 早先两版是各自独立的整幅面(海域=外接矩形, 陆地=岸线环), 叠在一起时
    # ArcMap 会把陆地压在海域下面, 图上只剩一片蓝。这里改成:
    #   陆地 = 陆域环 - 内部水域环;  海域 = 图幅矩形 - 陆地
    from shapely.geometry import box
    from shapely.ops import unary_union

    b = config.BBOX
    pad = 0.02
    rect = box(b["lon_min"] - pad, b["lat_min"] - pad,
               b["lon_max"] + pad, b["lat_max"] + pad)

    def _poly(ring):
        p = Polygon(ring)
        return p if p.is_valid else p.buffer(0)

    land_polys = [_poly(r["ring"]) for r in model["rings"]
                  if r["kind"] == "land" and len(r["ring"]) >= 4]
    hole_polys = [_poly(r["ring"]) for r in model["rings"]
                  if r["kind"] == "water" and len(r["ring"]) >= 4]
    land = unary_union([p for p in land_polys if not p.is_empty])
    # 只减"落在陆地内部"的水域环(湖/泻湖)。整幅底水面(群岛图幅的海域底座,
    # 其外环就是图幅矩形)不是孔洞 —— 一并减掉会把陆地减成空, mxd 里一片空白。
    inner = [p for p in hole_polys
             if not p.is_empty and any(p.within(lp) for lp in land_polys
                                       if not lp.is_empty)]
    if inner:
        land = land.difference(unary_union(inner))
    out["water"] = gpd.GeoDataFrame(
        [{"gb_type": "water", "name": u"海域"}],
        geometry=[rect.difference(land)], crs=CRS)
    out["land"] = gpd.GeoDataFrame(
        [{"gb_type": "land", "name": u"陆地"}], geometry=[land], crs=CRS)
    return out


def write_symbols():
    """GB 12319 符号图元 + 罗经花 -> symbols/*.png。"""
    os.makedirs(SYM_DIR, exist_ok=True)
    if render_icons is None:
        raise RuntimeError("无法加载符号渲染模块")
    icons = render_icons()
    import base64
    for name, (px, b64) in icons.items():
        with open(os.path.join(SYM_DIR, f"{name}.png"), "wb") as f:
            f.write(base64.b64decode(b64))

    # 罗经花(图廓整饰用)
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    fig, ax = plt.subplots(figsize=(2.4, 2.4), dpi=200)
    ax.set_aspect("equal")
    ax.axis("off")
    th = np.linspace(0, 2 * np.pi, 129)
    for r, lw in ((1.0, 1.4), (0.82, 0.7), (0.6, 0.9)):
        ax.plot(r * np.cos(th), r * np.sin(th), color="#1A1A1A", lw=lw)
    for deg in range(0, 360, 5):
        a = np.radians(90 - deg)
        ln = 0.16 if deg % 30 == 0 else 0.08
        ax.plot([(1 - ln) * np.cos(a), np.cos(a)],
                [(1 - ln) * np.sin(a), np.sin(a)], color="#1A1A1A", lw=0.6)
    ax.fill([0, 0.07, 0, -0.07], [0.72, 0, -0.1, 0], color="#1A1A1A")
    ax.fill([0, 0.07, 0, -0.07], [-0.72, 0, 0.1, 0], color="#8a8a8a")
    mag = np.radians(90 - 4.5)
    ax.annotate("", xy=(0.6 * np.cos(mag), 0.6 * np.sin(mag)), xytext=(0, 0),
                arrowprops=dict(arrowstyle="-|>", color="#C2352C", lw=1.6))
    ax.set_xlim(-1.15, 1.15)
    ax.set_ylim(-1.15, 1.15)
    fig.savefig(os.path.join(SYM_DIR, "罗经花.png"), transparent=True,
                bbox_inches="tight", pad_inches=0.02)
    plt.close(fig)
    return sorted(os.listdir(SYM_DIR))


def write_symbols_bmp(px=160):
    """ArcMap 10.x 图片标记符号 -> symbols_bmp/*.bmp。

    10.x 对带 alpha 的 PNG 支持差(符号渲染不出来), 所以用白底 BMP + 白色
    设为透明色(见 arcgis/apply_symbols_ao.py:picture)。按 alpha bbox 裁剪
    方形化, 避免图标只占画布一角。ArcMap 用相对路径 symbols_bmp\\ 引用,
    故必须与 mxd 同级(G20 校验)。
    """
    from io import BytesIO
    import base64
    from PIL import Image
    os.makedirs(BMP_DIR, exist_ok=True)
    if render_icons is None:
        raise RuntimeError("无法加载符号渲染模块")
    n = 0
    for name, (_px, b64) in render_icons(px=px).items():
        im = Image.open(BytesIO(base64.b64decode(b64))).convert("RGBA")
        box = im.split()[-1].getbbox()
        if box:
            im = im.crop(box)
        w, h = im.size
        side = max(w, h)
        canvas = Image.new("RGBA", (side, side), (255, 255, 255, 0))
        canvas.paste(im, ((side - w) // 2, (side - h) // 2), im)
        flat = Image.new("RGB", (side, side), (255, 255, 255))
        flat.paste(canvas, (0, 0), canvas)
        flat.save(os.path.join(BMP_DIR, name + ".bmp"), format="BMP")
        n += 1
    return n


def _page_size_hint():
    """按 1:N 比例尺反算地图面尺寸, 给出能装下的最小纸面(含 250mm 整饰边)."""
    import math
    lat = (config.BBOX["lat_min"] + config.BBOX["lat_max"]) / 2.0
    w_m = ((config.BBOX["lon_max"] - config.BBOX["lon_min"]) * 111320.0
           * math.cos(math.radians(lat)))
    h_m = ((config.BBOX["lat_max"] - config.BBOX["lat_min"]) * 110570.0)
    sc = float(config.CHART["scale_denom"])
    w_mm, h_mm = w_m / sc * 1000.0, h_m / sc * 1000.0
    need_w, need_h = w_mm + 250.0, h_mm + 250.0
    for name, (pw, ph) in (("A4", (297, 210)), ("A3", (420, 297)),
                           ("A2", (594, 420)), ("A1", (841, 594)),
                           ("A0", (1189, 841))):
        if pw >= need_w and ph >= need_h:
            return (f"{name} 横({pw}x{ph}mm) —— 地图面 {w_mm:.0f}x{h_mm:.0f}mm"
                    f" @1:{int(sc):,}")
    return (f"超出 A0: 需 {need_w:.0f}x{need_h:.0f}mm; 地图面 {w_mm:.0f}x{h_mm:.0f}mm")


def build_advice(model, layers, sym_files):
    """智能制图决策书 —— 本工作流最核心的"智能"输出。"""
    qa_path = os.path.join(config.OUTPUT_DIR, "qa_report.json")
    qa = json.load(open(qa_path, encoding="utf-8")) if os.path.exists(qa_path) else {}

    advice = {
        "chart": {
            "title": config.CHART["title"],
            "chart_no": config.CHART["chart_no"],
            "place": config.SPEC.get("place", ""),
            "chart_type": config.CHART["chart_type"],
            "scale": f"1:{config.CHART['scale_denom']:,}",
            "projection": config.CHART["projection"],
            "sounding_datum": config.CHART["sounding_datum"],
            "height_datum": config.CHART["height_datum"],
            "safety_depth_m": config.CHART["safety_depth_m"],
            "extent_wgs84": [config.BBOX["lon_min"], config.BBOX["lat_min"],
                             config.BBOX["lon_max"], config.BBOX["lat_max"]],
        },
        # 资料精度声明: 供 layout_ao 画在图廓"制图说明"区
        "data_quality": model.get("meta", {}).get("data_quality", {}),
        # 图例只列本图实际出现的符号: 供 arcgis/layout_ao.py 过滤图例条目
        "legend_types": sorted({
            f["type"] for f in (model["aids"] + model.get("derived", [])
                                + model.get("demo", []))}),
        "buoy_sides": sorted({
            f.get("attrs", {}).get("side") for f in model["aids"]
            if f["type"] == "buoy_lateral"} - {None}),
        "scale_advice": (
            f"1:{config.CHART['scale_denom']:,} 港湾图制图决策: "
            "障碍物与助航标志全部保留(航行安全优先, 不做取舍); "
            "水深点图上间距约 9.6mm, 达到详查密度, 不再抽稀; "
            "岸线不化简(0.5mm 限定指标以下的弯曲保留); "
            f"等深线取 5/10/20/30/50m, 安全等深线 "
            f"{config.CHART['safety_depth_m']}m 加粗"),
        "layers": [
            {"name": "深度分层设色", "source": "web海图 tints(如需)",
             "draw_order": 1, "symbol": {"type": "raster_or_skip"}},
            {"name": "岸线", "gpkg_layer": "coastline", "draw_order": 2,
             "symbol": {"type": "single_line", "color": [26, 26, 26],
                        "width_pt": 1.1},
             "label": None},
            {"name": "等深线", "gpkg_layer": "contours", "draw_order": 3,
             "symbol": {"type": "unique_values", "field": "is_safety",
                        "classes": {"true": {"color": [0, 80, 160], "width_pt": 1.35},
                                    "false": {"color": [156, 107, 63], "width_pt": 0.7}}},
             "label": {"field": "level_m", "color": [0, 80, 160], "size_pt": 7}},
            {"name": "水深注记", "gpkg_layer": "soundings", "draw_order": 4,
             "symbol": {"type": "point_no_symbol"},
             "label": {"field": "depth_m", "font_style": "italic",
                       "color": [20, 48, 74], "size_pt": 7.5,
                       "note": "GB12319: 实测水深斜体, 不可靠直体, 特殊水深加点"}},
            {"name": "碍航物", "gpkg_layer": "hazards", "draw_order": 5,
             "symbol": {"type": "unique_values", "field": "gb_type",
                        "picture_marker": {
                            "rock_exposed": "ic_rock_exposed.png",
                            "rock_drying": "ic_rock_drying.png",
                            "rock_awash": "ic_rock_awash.png",
                            "rock_covered": "ic_rock_covered.png",
                            "wreck_dangerous": "ic_wreck_danger.png",
                            "wreck_known_depth": "ic_wreck_depth.png",
                            "wreck_superstructure": "ic_wreck_super.png"}},
             "label": {"field": "name", "color": [176, 0, 0], "size_pt": 7}},
            {"name": "助航标志", "gpkg_layer": "aids", "draw_order": 6,
             "symbol": {"type": "unique_values", "field": "gb_type",
                        "picture_marker": {
                            "lighthouse": "ic_lighthouse.png",
                            "beacon": "ic_beacon.png",
                            "buoy_lateral": "ic_buoy_port.png",
                            "beacon_special": "ic_buoy_special.png",
                            "virtual_aton": "ic_virtual.png"}},
             "label": {"field": "name", "color": [138, 0, 112], "size_pt": 7,
                       "note": "灯质注记紫红, 格式 节奏[色]周期s 灯高m 射程M"}},
            {"name": "线状设施", "gpkg_layer": "lines", "draw_order": 7,
             "symbol": {"type": "single_line", "color": [51, 51, 51],
                        "width_pt": 1.4}},
            {"name": "面状界线", "gpkg_layer": "areas", "draw_order": 8,
             "symbol": {"type": "single_fill", "outline": [176, 0, 128],
                        "outline_width_pt": 1.1, "dash": True}},
            {"name": "点状注记(底质/高程)", "gpkg_layer": "notes", "draw_order": 9,
             "symbol": {"type": "point_no_symbol"},
             "label": {"field": "bot_code", "color": [26, 26, 26], "size_pt": 6.5,
                       "note": "底质 soM/cS/S/M; 高程点带小三角(用 height_m 标注)"}},
        ],
        "label_rules": {
            "sounding": "斜体(实测)/直体(不可靠); 20m内一位小数; 特殊水深前加点",
            "drying_height": "数字下加横线(用标注下划线样式)",
            "light_note": "紫红 #B00080: 节奏[颜色][组数]周期s 灯高m 射程M",
            "bottom_sample": "白底半透明垫底, 如 soM/cS/S/M",
            "conflict": "标注冲突优先级: 危险物 > 助航标志 > 水深 > 一般注记",
        },
        "layout": {
            "page": _page_size_hint(),
            "title_block": ["图名", "图号", "比例尺", "投影", "深度/高程基准面",
                            "磁差与年差", "潮信", "资料来源", "演示声明(红字)"],
            "elements": ["内图廓+1'分度带", "经纬网2'", "罗经花(罗经花.png)",
                         "比例尺条", "图例(用 symbols/ 图元)", "图幅注记",
                         "出版说明"],
        },
        "qa_summary": qa.get("summary", {}),
        "qa_warns": [c for c in qa.get("checks", []) if c["level"] != "PASS"],
        "compliance": [
            "演示产品, 不得用于航海; 正式出版须测绘资质与实测数据",
            "数据署名: GEBCO 2020 / ©OpenStreetMap(ODbL) / OpenSeaMap",
            "坐标 2000国家大地坐标系(航海用途等同 WGS-84)",
        ],
        "symbols_available": sym_files,
    }
    return advice


def main():
    os.makedirs(SYM_DIR, exist_ok=True)
    os.makedirs(SHP_DIR, exist_ok=True)
    model = json.load(open(os.path.join(config.DATA_DIR, "features.json"),
                           encoding="utf-8"))

    print("[arcgis] 导出 Shapefile / GeoPackage ...")
    layers = collect_layers(model)
    gpkg = os.path.join(OUT_DIR, "海图数据.gpkg")
    if os.path.exists(gpkg):
        os.remove(gpkg)
    for name, gdf in layers.items():
        shp = os.path.join(SHP_DIR, f"{name}.shp")
        if len(gdf) == 0:
            # 空图层: 只写 shp 占位(保证 mxd 数据源可解析), gpkg 空层写盘易失败, 跳过
            _write_empty_shp(shp, _GEOM_TYPE.get(name, "Point"))
            print(f"  {name:<12} 0 要素 (空图层占位)")
            continue
        gdf.to_file(shp, encoding="utf-8")
        gdf.to_file(gpkg, layer=name, driver="GPKG")
        print(f"  {name:<12} {len(gdf)} 要素")
    # File Geodatabase(ArcMap 也认; 依赖 GDAL OpenFileGDB 写支持, 失败可忽略)
    try:
        gdb = os.path.join(OUT_DIR, "海图数据.gdb")
        if os.path.exists(gdb):
            # 不直接 rmtree: FileGDB 内文件多(66+), 会触发安全删除守卫,
            # 且重跑失败时旧数据不可恢复。改为带时间戳重命名备份。
            import shutil
            from datetime import datetime
            bak = gdb + ".bak_" + datetime.now().strftime("%Y%m%d%H%M%S")
            os.rename(gdb, bak)
            print(f"  FileGDB 旧版已备份: {os.path.basename(bak)}")
        for name, gdf in layers.items():
            if not len(gdf):
                continue                      # 空图层不进 FileGDB(会中断整块写入)
            gdf.to_file(gdb, layer=name, driver="OpenFileGDB")
        print("  FileGDB: 海图数据.gdb (ArcMap 可直接添加)")
    except Exception as e:  # noqa: BLE001
        print(f"  FileGDB 跳过({e}), ArcMap 请用 shp/")

    print("[arcgis] 导出符号图元 ...")
    sym_files = write_symbols()
    print(f"  {len(sym_files)} 个 PNG")
    n_bmp = write_symbols_bmp()
    print(f"  {n_bmp} 个 BMP (ArcMap 图片标记符号)"[:200])

    lyr_dir = os.path.join(OUT_DIR, "lyr")
    os.makedirs(lyr_dir, exist_ok=True)
    lyr_readme = os.path.join(lyr_dir, "README.txt")
    if not os.path.exists(lyr_readme):
        with open(lyr_readme, "w", encoding="utf-8") as f:
            f.write("此目录存放 ArcMap .lyr 符号模板(一次性配置, 见 docs/06 \u00a73)。\n")
    print("[arcgis] 生成智能制图决策书 ...")
    advice = build_advice(model, layers, sym_files)
    ap = os.path.join(OUT_DIR, "制图建议.json")
    json.dump(advice, open(ap, "w", encoding="utf-8"), ensure_ascii=False,
              indent=2)
    print(f"[arcgis] 数据包就绪 -> {OUT_DIR}")
    print("  下一步: 在 ArcGIS Pro 的 Python 中运行 arcgis/make_chart_arcmap.py")


if __name__ == "__main__":
    main()
