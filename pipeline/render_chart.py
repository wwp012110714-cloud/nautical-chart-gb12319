# -*- coding: utf-8 -*-
"""
工作流阶段③: 海图渲染 (GB 12319-2022 图式)
==========================================
输入: data/features.json
输出: output/海图_GB12319_演示图.png / .svg / .pdf

图面布局(GB 12319 图廓整饰):
  - 内图廓 + 分度带(每 1' 黑白格), 经纬网 2'
  - 分层设色: 陆地土黄 / 0-2 / 2-5 / 5-10 / 10-20 / >20 m
  - 海岸线(平均大潮高潮线, 黑实线), 等深线(棕), 安全等深线加粗
  - 水深注记(实测斜体) / 干出高度(下加横线) / 底质 / 灯质注记(紫红)
  - 罗经花(真北+磁北), 比例尺, 标题栏(图名/图号/基准面/潮信/图例/资料来源)
"""
import json
import math
import os
import sys

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import Rectangle, Polygon
from matplotlib.collections import LineCollection

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config
import gb12319 as gb
import legend as legend_mod

M_PER_DEG = gb.EARTH_M_PER_DEG


def merc_y(lat):
    """墨卡托 y(度)。"""
    return math.degrees(math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)))


def load_model():
    with open(os.path.join(config.DATA_DIR, "features.json"), encoding="utf-8") as f:
        return json.load(f)


def register_font():
    if os.path.exists(config.FONT_PATH):
        font_manager.fontManager.addfont(config.FONT_PATH)
        name = font_manager.FontProperties(fname=config.FONT_PATH).get_name()
        plt.rcParams["font.family"] = name
        plt.rcParams["axes.unicode_minus"] = False
        return name
    return "sans-serif"


# ------------------------------------------------------------------ 主渲染
def render(model, out_prefix):
    b = config.BBOX
    ch = config.CHART
    st = gb.ChartStyle(ch["scale_denom"], (b["lat_min"] + b["lat_max"]) / 2,
                       config.STYLE["font"], config.STYLE)

    x0, x1 = b["lon_min"], b["lon_max"]
    y0, y1 = merc_y(b["lat_min"]), merc_y(b["lat_max"])
    lon_span, lat_span = x1 - x0, y1 - y0

    # 图幅(毫米): 图上1mm = scale/1000 m 实地
    paper_w = lon_span * st.m_per_deg * 1000 / ch["scale_denom"]
    paper_h = lat_span * st.m_per_deg * 1000 / ch["scale_denom"]
    # 图廓外留白(毫米)
    mL, mR, mT, mB = 10, 10, 16, 22
    fig_w, fig_h = (paper_w + mL + mR) / 25.4, (paper_h + mT + mB) / 25.4
    fig = plt.figure(figsize=(fig_w, fig_h), dpi=200)
    ax = fig.add_axes([mL / 25.4 / fig_w, mB / 25.4 / fig_h,
                       paper_w / 25.4 / fig_w, paper_h / 25.4 / fig_h])
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect("equal")
    ax.axis("off")

    # ---- 分层设色 (GEBCO 网格) ----
    g = model["grid"]
    X, Y = np.meshgrid(g["lons"], [merc_y(v) for v in g["lats"]])
    Z = np.array(g["z"])
    levels = [-500, 0, 2, 5, 10, 20, 500]
    colors = [config.STYLE["tint_land"], config.STYLE["tint_0_2"],
              config.STYLE["tint_2_5"], config.STYLE["tint_5_10"],
              config.STYLE["tint_10_20"], config.STYLE["tint_deep"]]
    ax.contourf(X, Y, Z, levels=levels, colors=colors, zorder=2)

    # ---- 陆地(岸线环: 依比例填色+海岸线) ----
    for r in model["rings"]:
        if r["kind"] != "land":
            continue
        pts = np.array(r["ring"])
        xs, ys = pts[:, 0], [merc_y(v) for v in pts[:, 1]]
        ax.add_patch(Polygon(np.column_stack([xs, ys]), closed=True,
                             fc=config.STYLE["tint_land"],
                             ec=config.STYLE["coastline"],
                             lw=config.STYLE["line_coast"], zorder=8))

    # ---- 等深线 (安全等深线加粗蓝色, 其余棕色细线) ----
    safety = ch["safety_depth_m"]
    for layer in model["contours"]:
        lv = layer["level"]
        is_safety = abs(lv - safety) < 1e-6
        lw = 1.35 if is_safety else config.STYLE["line_contour"]
        col = config.STYLE["contour_safety"] if is_safety else config.STYLE["contour"]
        for path in layer["paths"]:
            xs = [p[0] for p in path]
            ys = [merc_y(p[1]) for p in path]
            ax.plot(xs, ys, color=col, lw=lw, zorder=10)
            # 等深线注记(线中央断开注记)
            if len(path) > 8:
                mid = path[len(path) // 2]
                ax.text(mid[0], merc_y(mid[1]), f"{lv:g}",
                        fontsize=st.pt(1.15), color=col, fontfamily=st.font,
                        ha="center", va="center", zorder=11,
                        bbox=dict(fc="white", ec="none", alpha=0.65, pad=0.4))

    # ---- 水深注记 ----
    for s in model["soundings"]:
        gb.sounding_label(ax, st, s["lon"], merc_y(s["lat"]), s["depth"],
                          reliable=s["reliable"], special=s.get("special", False))

    # ---- 线/面状要素 ----
    for f in model["aids"] + model.get("derived", []) + model["demo"]:
        t = f["type"]
        gm = f["geom"]
        at = f.get("attrs", {})
        if gm["kind"] == "line":
            xs = [p[0] for p in gm["coords"]]
            ys = [merc_y(p[1]) for p in gm["coords"]]
            if t == "pipeline":
                ax.plot(xs, ys, color="black", lw=1.4, zorder=14)
                ax.plot(xs, ys, color="white", lw=0.6, ls=(0, (2, 2)), zorder=14)
                mid = gm["coords"][len(gm["coords"]) // 2]
                ax.text(mid[0], merc_y(mid[1]), "海底管线·禁锚",
                        fontsize=st.pt(1.1), color=gb.BLACK, fontfamily=st.font,
                        ha="center", va="bottom", zorder=22,
                        bbox=dict(fc="white", ec="none", alpha=0.6, pad=0.3))
            elif t == "dredged_channel":
                ax.plot(xs, ys, color="black", lw=0.8, ls=(0, (4, 2)), zorder=13)
                mid = gm["coords"][len(gm["coords"]) // 2]
                ax.text(mid[0], merc_y(mid[1]),
                        f"疏浚航道 {at.get('dredged_depth','')}m",
                        fontsize=st.pt(1.1), color=gb.BLACK, fontfamily=st.font,
                        ha="center", va="center", zorder=22,
                        bbox=dict(fc="white", ec="none", alpha=0.6, pad=0.3))
            elif t == "anchorage":
                ax.plot(xs, ys, color=gb.BLACK, lw=0.8, ls=(0, (5, 2)), zorder=13)
                c = gm["coords"][len(gm["coords"]) // 2]
                gb.anchor_symbol(ax, st, c[0], merc_y(c[1]))
                ax.text(c[0], merc_y(c[1]) - st.mm2deg(2.4),
                        at.get("name", "锚地"),
                        fontsize=st.pt(1.15), color=gb.BLACK, fontfamily=st.font,
                        ha="center", va="top", zorder=22)
            elif t == "deep_channel":
                # 深水航道中轴(由 >=10m 水域派生, 示意性): 粗长虚线
                ax.plot(xs, ys, color=gb.MAGENTA, lw=1.8,
                        ls=(0, (8, 2.5, 1.5, 2.5)), zorder=16)
                c = gm["coords"][len(gm["coords"]) // 2]
                ax.text(c[0], merc_y(c[1]) + st.mm2deg(1.6),
                        "深水航道(10m等深线内, 示意)",
                        fontsize=st.pt(1.45), color=gb.MAGENTA,
                        fontfamily=st.font, fontweight="bold",
                        ha="center", va="bottom", zorder=23,
                        bbox=dict(fc="white", ec="none", alpha=0.72, pad=0.4))
            elif t == "separation_zone":
                ax.plot(xs, ys, color=gb.MAGENTA, lw=1.0, zorder=13)
                c = gm["coords"][len(gm["coords"]) // 2]
                ax.text(c[0], merc_y(c[1]), "分隔线",
                        fontsize=st.pt(1.05), color=gb.MAGENTA,
                        fontfamily=st.font, ha="center", va="bottom", zorder=22)
        elif gm["kind"] == "polygon":
            pts = np.array(gm["coords"])
            xs, ys = pts[:, 0], np.array([merc_y(v) for v in pts[:, 1]])
            if t == "wind_farm":
                ax.add_patch(Polygon(np.column_stack([xs, ys]), closed=True,
                                     fc="none", ec=gb.BLACK, lw=0.9,
                                     ls=(0, (5, 2)), zorder=13))
                n = at.get("turbines", 6)
                cols_n = 3
                pad_x = (xs.max() - xs.min()) * 0.16
                pad_y = (ys.max() - ys.min()) * 0.22
                for i in range(n):
                    r_i, c_i = divmod(i, cols_n)
                    n_rows = (n + cols_n - 1) // cols_n
                    gx = xs.min() + pad_x + (xs.max() - xs.min() - 2 * pad_x) * \
                        (c_i / max(cols_n - 1, 1))
                    gy = ys.max() - pad_y - (ys.max() - ys.min() - 2 * pad_y) * \
                        (r_i / max(n_rows - 1, 1))
                    gb.wind_turbine(ax, st, gx, gy)
                cx, cy = xs.mean(), ys.mean()
                ax.text(cx, cy, at.get("name", "风电场"),
                        fontsize=st.pt(1.2), color=gb.BLACK, fontfamily=st.font,
                        ha="center", va="center", zorder=22,
                        bbox=dict(fc="white", ec="none", alpha=0.6, pad=0.4))
            elif t == "shoal":
                ax.add_patch(Polygon(np.column_stack([xs, ys]), closed=True,
                                     fc="none", ec="#7C9AB3", lw=0.35,
                                     ls=(0, (1, 1.8)), hatch="..",
                                     zorder=12))
                if at.get("label"):
                    cx, cy = xs.mean(), ys.mean()
                    ax.text(cx, cy, "浅滩 <5m", fontsize=st.pt(1.15),
                            color="#1F4E79", fontfamily=st.font,
                            ha="center", va="center", zorder=22,
                            bbox=dict(fc="white", ec="none", alpha=0.66,
                                      pad=0.3))
            elif t == "restricted_area":
                ax.add_patch(Polygon(np.column_stack([xs, ys]), closed=True,
                                     fc="none", ec=gb.MAGENTA, lw=1.0,
                                     ls=(0, (4, 2)), zorder=13))
                cx, cy = xs.mean(), ys.mean()
                ax.text(cx, cy, f"{at.get('name','')}\n{at.get('note','')}",
                        fontsize=st.pt(1.15), color=gb.MAGENTA, fontfamily=st.font,
                        ha="center", va="center", zorder=22,
                        bbox=dict(fc="white", ec="none", alpha=0.6, pad=0.4))

    # ---- 点状要素(礁石/沉船/助航标志/底质/高程) ----
    for f in model["aids"] + model.get("derived", []) + model["demo"]:
        gm, at, t = f["geom"], f.get("attrs", {}), f["type"]
        if gm["kind"] != "point":
            continue
        lon, lat = gm["coords"]
        x, y = lon, merc_y(lat)
        if t == "rock_exposed":
            gb.rock_exposed(ax, st, x, y, at.get("height"))
            ax.text(x, y + st.mm2deg(2.2), at.get("name", ""),
                    fontsize=st.pt(1.05), color=gb.BLACK, fontfamily=st.font,
                    ha="center", zorder=21)
        elif t == "rock_drying":
            gb.rock_drying(ax, st, x, y, at.get("drying_height", 0))
        elif t == "rock_awash":
            gb.rock_awash(ax, st, x, y)
        elif t == "rock_covered":
            gb.rock_covered(ax, st, x, y, at.get("depth"),
                            at.get("dangerous", True))
        elif t == "wreck_dangerous":
            gb.wreck_dangerous(ax, st, x, y)
        elif t == "wreck_known_depth":
            gb.wreck_known_depth(ax, st, x, y, at.get("depth"))
        elif t == "wreck_superstructure":
            gb.wreck_superstructure(ax, st, x, y, at.get("drying"))
        elif t == "lighthouse":
            gb.lighthouse(ax, st, x, y)
            gb.light_note(ax, st, x + st.mm2deg(2.2), y + st.mm2deg(0.5),
                          at.get("light_character", ""), at.get("light_period"),
                          at.get("height"), at.get("range"),
                          at.get("colour"))
            ax.text(x, y - st.mm2deg(2.6), at.get("name", ""),
                    fontsize=st.pt(1.1), color=gb.BLACK, fontfamily=st.font,
                    ha="center", va="top", zorder=21)
        elif t == "beacon":
            gb.beacon(ax, st, x, y)
            gb.light_note(ax, st, x + st.mm2deg(1.8), y + st.mm2deg(0.3),
                          at.get("light_character", ""), at.get("light_period"),
                          at.get("height"), at.get("range"), at.get("colour"))
        elif t == "buoy_lateral":
            gb.buoy_lateral(ax, st, x, y, at.get("side", "port"),
                            at.get("shape", "pillar"), at.get("colour", "红"))
            ch_txt = at.get("light_character") or ""
            per = at.get("light_period")
            note = f"{ch_txt}{per}s" if per else ch_txt
            gb.light_note(ax, st, x + st.mm2deg(1.8), y - st.mm2deg(0.8),
                          note or at.get("name", ""))
        elif t == "beacon_special":
            gb.buoy_special(ax, st, x, y)
            ch_txt = at.get("light_character") or ""
            per = at.get("light_period")
            grp = at.get("light_group")
            note = f"{ch_txt}({grp}){per}s" if grp and per else f"{ch_txt}{per or ''}"
            gb.light_note(ax, st, x + st.mm2deg(1.8), y - st.mm2deg(0.8),
                          note, colour=at.get("light_colour", "黄"))
        elif t == "virtual_aton":
            gb.virtual_aton(ax, st, x, y)
            ax.text(x + st.mm2deg(2.0), y, f"{at.get('name','')}\n(AIS虚拟航标)",
                    fontsize=st.pt(1.0), color=gb.MAGENTA, fontfamily=st.font,
                    ha="left", va="center", zorder=21)
        elif t == "bottom_sample":
            gb.bottom_sample(ax, st, x, y, at.get("code", ""))
        elif t == "height_point":
            gb.height_point(ax, st, x, y, at.get("height", 0))

    # ---- 罗经花 (置于西北部开阔水域) ----
    gb.compass_rose(ax, st, x0 + lon_span * 0.13, y0 + lat_span * 0.86,
                    6.5, 4.5, "4°30′西", "年差约6′东", west=True)

    # ---------------------------------------------------------- 图廓整饰
    # 内图廓 + 分度带
    for spine_w in (0.2, 2.2):
        pass
    rect = Rectangle((x0, y0), lon_span, lat_span, fill=False, ec="black",
                     lw=2.2, zorder=40)
    ax.add_patch(rect)

    # 分度带: 每 1' 黑白格
    mm1 = st.mm2deg(1.0)
    band = st.mm2deg(1.8)
    for base in ("lat", "lon"):
        if base == "lat":
            v = b["lat_min"]
            while v < b["lat_max"]:
                seg_end = min(math.floor(v * 60 + 1) / 60, b["lat_max"])
                frac = int(round(v * 60)) % 2
                c = "black" if frac == 0 else "white"
                ax.add_patch(Rectangle((x0, merc_y(v)), band,
                                       merc_y(seg_end) - merc_y(v),
                                       fc=c, ec="black", lw=0.25, zorder=41))
                ax.add_patch(Rectangle((x1 - band, merc_y(v)), band,
                                       merc_y(seg_end) - merc_y(v),
                                       fc=c, ec="black", lw=0.25, zorder=41))
                v = seg_end
        else:
            v = b["lon_min"]
            while v < b["lon_max"]:
                seg_end = min(math.floor(v * 60 + 1) / 60, b["lon_max"])
                frac = int(round(v * 60)) % 2
                c = "black" if frac == 0 else "white"
                ax.add_patch(Rectangle((v, y0), seg_end - v, band,
                                       fc=c, ec="black", lw=0.25, zorder=41))
                ax.add_patch(Rectangle((v, y1 - band), seg_end - v, band,
                                       fc=c, ec="black", lw=0.25, zorder=41))
                v = seg_end

    # 经纬网 2' + 边缘注记
    step = ch["grid_interval_min"]
    v = math.ceil(b["lat_min"] * 60 / step) * step / 60
    while v < b["lat_max"]:
        ax.plot([x0, x1], [merc_y(v)] * 2, color="black", lw=0.3,
                ls=(0, (1, 3)), zorder=9)
        ax.text(x0 + band + st.mm2deg(0.4), merc_y(v),
                f"{int(v)}°{round((v % 1) * 60):02d}′",
                fontsize=st.pt(1.0), color="black", fontfamily=st.font,
                va="center", ha="left", zorder=41)
        v += step / 60
    v = math.ceil(b["lon_min"] * 60 / step) * step / 60
    while v < b["lon_max"]:
        ax.plot([v, v], [y0, y1], color="black", lw=0.3, ls=(0, (1, 3)), zorder=9)
        ax.text(v, y1 - band - st.mm2deg(0.3),
                f"{int(v)}°{round((v % 1) * 60):02d}′",
                fontsize=st.pt(1.0), color="black", fontfamily=st.font,
                va="top", ha="center", zorder=41)
        v += step / 60

    # ---- 标题栏(图内左下, 白底黑框) ----
    tb_w, tb_h = st.mm2deg(96), st.mm2deg(52)
    tb_x, tb_y = x0 + st.mm2deg(4), y0 + st.mm2deg(4)
    ax.add_patch(Rectangle((tb_x, tb_y), tb_w, tb_h, fc="white", ec="black",
                           lw=1.2, zorder=35))
    tx = tb_x + st.mm2deg(3)
    ty = tb_y + tb_h - st.mm2deg(5)
    def line(txt, dy, size=1.35, color="black", weight="normal", x=tx):
        nonlocal ty
        ty -= st.mm2deg(dy)
        ax.text(x, ty, txt, fontsize=st.pt(size), color=color,
                fontfamily=st.font, fontweight=weight, va="center", ha="left",
                zorder=36)

    line(ch["title"], 5.5, size=3.2, weight="bold")
    line(f"图号 {ch['chart_no']}    版次 {ch['edition']}", 4.6, size=1.2)
    line(f"比例尺 1:{ch['scale_denom']:,}    投影 {ch['projection']}    "
         f"坐标系 {ch['crs_note']}", 3.8, size=1.05)
    line(f"深度基准面: {ch['sounding_datum']}   单位: {ch['unit']}", 3.6, size=1.05)
    line(f"高程基准面: {ch['height_datum']}", 3.4, size=1.05)
    line(f"{config.MAGNETIC['variation']} ({config.MAGNETIC['year']})   "
         f"{config.MAGNETIC['annual_change']}", 3.4, size=1.05)
    tides = "   ".join(f"{k} {v}" for k, v in config.TIDES[:3])
    line(f"潮信: {tides}", 3.4, size=1.0)
    line("资料来源: 水深 GEBCO 2020; 岸线/管线 ©OpenStreetMap(ODbL); "
         "航标 OpenSeaMap/海事通告", 3.4, size=0.95)
    line("水深注记: 斜体为实测水深, 直体为深度不准确; 加点者为特殊水深",
         3.2, size=0.95)
    dq = model.get("meta", {}).get("data_quality", {})
    qsum = dq.get("levels", {})
    if qsum:
        line("资料精度: 公开矢量 %d / 低精度示意 %d / 演示 %d 项; "
             "GEBCO 约450m网格仅作示意"
             % (qsum.get("medium", 0), qsum.get("low", 0),
                qsum.get("demo", 0)), 3.2, size=0.9, color="#B00000")
    line("深水航道中轴/浅滩范围/管线禁锚区由公开数据派生推断, 非实测; "
         "本图不得用于航海!", 3.4, size=0.95, color="#B00000")

    # ---- 图例(标题栏右侧, 独立 inset 坐标系避免被图面要素压盖) ----
    # 图例只列本图实际出现的符号(见 legend.py): 图幅内没有的要素类型不写
    present = legend_mod.present_types(
        model["aids"] + model.get("derived", []) + model.get("demo", []))
    sides = {f.get("attrs", {}).get("side")
             for f in model["aids"] if f["type"] == "buoy_lateral"}
    PT_DRAW = {
        "rock_exposed": gb.rock_exposed,
        "rock_drying": lambda a, s, x, y: gb.rock_drying(a, s, x, y, 1.8),
        "rock_awash": gb.rock_awash, "rock_covered": gb.rock_covered,
        "wreck_dangerous": gb.wreck_dangerous,
        "wreck_known_depth": lambda a, s, x, y: gb.wreck_known_depth(a, s, x, y, 12),
        "wreck_superstructure": gb.wreck_superstructure,
        "lighthouse": gb.lighthouse, "beacon": gb.beacon,
        "beacon_special": gb.buoy_special, "virtual_aton": gb.virtual_aton,
        "seamark_other": gb.anchor_symbol, "wind_farm": gb.wind_turbine,
    }
    PT_LABEL = {"lighthouse": "灯塔", "beacon": "灯桩", "beacon_special": "专用标",
                "virtual_aton": "AIS虚拟航标", "seamark_other": "其他海图标志",
                "wreck_superstructure": "沉船(干出)", "wind_farm": "风力涡轮机",
                "rock_exposed": "明礁(屿)", "rock_drying": "干出礁",
                "rock_awash": "适淹礁", "rock_covered": "暗礁(危险)",
                "wreck_dangerous": "沉船(危险)",
                "wreck_known_depth": "沉船(已知深度)"}
    pt_items = []
    for t, _icon, default_label in legend_mod.POINT_SPEC:
        if t not in present:
            continue
        if t == "buoy_lateral":          # 左/右两种标形都在图例里分列
            if "port" in sides or not sides:
                pt_items.append((lambda a, s, x, y: gb.buoy_lateral(
                    a, s, x, y, "port"), "左侧标(红)"))
            if "starboard" in sides or not sides:
                pt_items.append((lambda a, s, x, y: gb.buoy_lateral(
                    a, s, x, y, "starboard"), "右侧标(绿)"))
            continue
        fn = PT_DRAW.get(t)
        if fn is None:
            continue
        pt_items.append((fn, PT_LABEL.get(t, default_label)))

    LN_LABEL = {"pipeline": "海底管线", "restricted_area": "禁锚区/界线",
                "deep_channel": "深水航道(示意)", "shoal": "浅滩 <5m",
                "anchorage": "锚地界线"}
    ln_items = [t for t, _s, _l in legend_mod.AREA_SPEC if t in present]
    n_rows_pt = max(1, (len(pt_items) + 1) // 2)

    lg_x = tb_x + tb_w + st.mm2deg(5)
    lg_w = 74.0
    lg_h = max(40.0, 10.5 + n_rows_pt * 6.0 + 1.5 + len(ln_items) * 5.4 + 3.0)
    ax.add_patch(Rectangle((lg_x, tb_y), st.mm2deg(lg_w), st.mm2deg(lg_h),
                           fc="white", ec="black", lw=1.2, zorder=35))
    lg_mm_x = mL + (lg_x - x0) / st.mm2deg(1.0)     # 图例框左下角(纸面毫米)
    lg_mm_y = mB + (tb_y - y0) / st.mm2deg(1.0)
    lgs = fig.add_axes([(lg_mm_x / 25.4 / fig_w), (lg_mm_y / 25.4 / fig_h),
                        (lg_w / 25.4 / fig_w), (lg_h / 25.4 / fig_h)])
    lgs.set_xlim(0, lg_w)
    lgs.set_ylim(0, lg_h)
    lgs.set_aspect("equal")
    lgs.axis("off")
    lgs.patch.set_visible(False)

    class _LegendStyle:
        """图例坐标系: 1 单位 = 1 毫米。"""
        scale_denom, lat_mid = 1000, 0

        def __init__(self, base):
            self.font, self.colors = base.font, base.colors

        def mm2deg(self, mm):
            return mm

        def pt(self, mm):
            return mm * 2.8346

    lst = _LegendStyle(st)
    lgs.text(4, lg_h - 4.5, "图  例", fontsize=lst.pt(1.8), fontweight="bold",
             fontfamily=st.font, ha="left", va="center")

    for i, (fn, label) in enumerate(pt_items):
        col, row = divmod(i, n_rows_pt)      # 先填满左列, 再填右列
        sx = 5.5 + col * 36
        yy = lg_h - 10.5 - row * 6.0
        fn(lgs, lst, sx, yy)
        lgs.text(sx + 5.5, yy, label, fontsize=lst.pt(1.05),
                 fontfamily=st.font, ha="left", va="center")

    # 线/面状图例(只画本图有的)
    y = lg_h - 10.5 - (n_rows_pt - 1) * 6.0 - 5.4
    for t in ln_items:
        if t == "pipeline":
            lgs.plot([5, 12], [y, y], color="black", lw=1.4)
        elif t == "restricted_area":
            lgs.plot([5, 12], [y, y], color=gb.MAGENTA, lw=1.0, ls=(0, (4, 2)))
        elif t == "deep_channel":
            lgs.plot([5, 12], [y, y], color=gb.MAGENTA, lw=1.8,
                     ls=(0, (6, 2, 1.2, 2)))
        elif t == "shoal":
            lgs.add_patch(Rectangle((5, y - 1.1), 7, 2.2, fc="none",
                                    ec="#5A7A96", lw=0.45,
                                    ls=(0, (1, 1.6)), hatch="...."))
        elif t == "anchorage":
            lgs.plot([5, 12], [y, y], color=gb.MAGENTA, lw=0.8, ls=(0, (2, 2)))
        lgs.text(14, y, LN_LABEL[t], fontsize=lst.pt(1.05),
                 fontfamily=st.font, va="center")
        y -= 5.4

    # ---- 比例尺(图廓外下方) ----
    bar_km = 5
    bar_mm = bar_km * 1e6 / ch["scale_denom"]   # 5km 实地 -> 图上毫米
    bx0, by = mL, mB - 12
    fig.text(bx0 / 25.4 / fig_w, by / 25.4 / fig_h, "0",
             fontsize=7, fontfamily=config.STYLE["font"], ha="center")
    fig.text((bx0 + bar_mm) / 25.4 / fig_w, by / 25.4 / fig_h,
             f"{bar_km} km", fontsize=7, fontfamily=config.STYLE["font"],
             ha="center")
    for i in range(5):
        c = "black" if i % 2 == 0 else "white"
        fig.add_artist(Rectangle(((bx0 + bar_mm * i / 5) / 25.4 / fig_w,
                                  (by - 1.2) / 25.4 / fig_h),
                                 bar_mm / 5 / 25.4 / fig_w, 1.2 / 25.4 / fig_h,
                                 fc=c, ec="black", lw=0.5))
    fig.text((bx0 + bar_mm + 12) / 25.4 / fig_w, (by - 1) / 25.4 / fig_h,
             f"比例尺 1:{ch['scale_denom']:,} (图上1厘米相当于实地"
             f"{ch['scale_denom']/100000:.1f}千米)",
             fontsize=8, fontfamily=config.STYLE["font"])

    # 图幅(GB 图廓外右下)
    fig.text(1 - mR / 25.4 / fig_w, (mB - 12) / 25.4 / fig_h,
             f"（{paper_w:.1f}×{paper_h:.1f}）", fontsize=7.5,
             fontfamily=config.STYLE["font"], ha="right")
    # 出版说明(图廓外下中)
    fig.text(0.5, (mB - 18) / 25.4 / fig_h,
             f"AI 海图制图工作流自动生成(GB 12319-2022 图式) · "
             f"演示图 · {ch['edition']} · 不得用于航海",
             fontsize=7.5, color="#B00000", fontfamily=config.STYLE["font"],
             ha="center")

    # ---- 输出 ----
    paths = []
    for ext in ("png", "svg", "pdf"):
        p = os.path.join(config.OUTPUT_DIR, f"{out_prefix}.{ext}")
        fig.savefig(p, dpi=200, facecolor="white")
        paths.append(p)
    plt.close(fig)
    return paths


if __name__ == "__main__":
    register_font()
    model = load_model()
    name = ("海图_GB12319_演示图" if config.BRIEF is None
            else "海图_" + config.CHART["chart_no"])
    outs = render(model, name)
    for p in outs:
        print("saved:", p)
