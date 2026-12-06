# -*- coding: utf-8 -*-
"""
工作流阶段②: 要素构建
======================
输入: data/cache/ 下的公开数据 (GEBCO/OSM/OpenSeaMap) + 演示要素(模拟航保通告解析)
输出: data/features.json —— 统一要素模型, 供渲染/QA/导出/网页图共用

处理要点(参考 geopandas 技能的空间处理模式, 纯标准库实现):
  1. 岸线拓扑重建: OSM 海岸线段 -> 链 -> 环(沿图廓闭合), 以 GEBCO 陆地掩膜判别水/陆
  2. 水深点: GEBCO 负高程取负为水深, 剔除落在陆地环内的点, 异常浅点标"特殊水深"
  3. 等深线: 网格等值线(2/5/10/20/30/50 m), 5 m 为安全等深线(依吃水可配)
  4. 航标: OpenSeaMap seamark 标签 -> GB 12319 图式类别(侧面标/专用标/虚拟标等)
  5. 演示要素: 礁石/沉船/灯塔/风电场/管线/航道/锚地/禁锚区等, 自动吸附到水域
"""
import json
import math
import os
import sys

import numpy as np
from matplotlib.path import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config

OUT = os.path.join(config.DATA_DIR, "features.json")


def load(name):
    with open(os.path.join(config.CACHE_DIR, name), encoding="utf-8") as f:
        return json.load(f)


# =============================================================== 岸线拓扑
def _snap(p, q=1e-5):
    return (round(p[0] / q) * q, round(p[1] / q) * q)


def assemble_coastline(coast):
    """OSM 海岸线 way/relation -> 闭合环列表(经度,纬度)。"""
    segments = []
    for e in coast["elements"]:
        tags = e.get("tags", {})
        if e["type"] == "way" and ("geometry" in e):
            if tags.get("natural") == "coastline" or tags.get("natural") == "land":
                pts = [(g["lon"], g["lat"]) for g in e["geometry"]]
                if len(pts) >= 4:
                    segments.append(pts)
        elif e["type"] == "relation":
            for m in e.get("members", []):
                if m.get("role") == "outer" and m.get("geometry"):
                    pts = [(g["lon"], g["lat"]) for g in m["geometry"]]
                    if len(pts) >= 4:
                        segments.append(pts)

    rings = []
    open_chains = []
    used = [False] * len(segments)
    # 已闭合的直接成环
    for i, s in enumerate(segments):
        if _snap(s[0]) == _snap(s[-1]):
            rings.append(s)
            used[i] = True
    # 其余按端点拼接成链
    chains = [s for i, s in enumerate(segments) if not used[i]]
    merged = True
    while merged:
        merged = False
        for i in range(len(chains)):
            if chains[i] is None:
                continue
            for j in range(i + 1, len(chains)):
                if chains[j] is None:
                    continue
                a, b = chains[i], chains[j]
                if _snap(a[-1]) == _snap(b[0]):
                    chains[i] = a + b[1:]
                elif _snap(a[-1]) == _snap(b[-1]):
                    chains[i] = a + list(reversed(b))[1:]
                elif _snap(a[0]) == _snap(b[-1]):
                    chains[i] = b + a[1:]
                elif _snap(a[0]) == _snap(b[0]):
                    chains[i] = list(reversed(a)) + b[1:]
                else:
                    continue
                chains[j] = None
                merged = True
    b = config.BBOX
    for c in chains:
        if c is None:
            continue
        if _snap(c[0]) == _snap(c[-1]):
            rings.append(c)
        else:
            open_chains.append(c)

    # 开放链沿图廓闭合成环(图廓裁切所致)
    def on_edge(p, tol=2e-4):
        return (abs(p[0] - b["lon_min"]) < tol or abs(p[0] - b["lon_max"]) < tol
                or abs(p[1] - b["lat_min"]) < tol or abs(p[1] - b["lat_max"]) < tol)

    def edge_path(p_from, p_to):
        """沿图廓从 p_from 走到 p_to(取较短方向), 途经角点。"""
        corners = [(b["lon_min"], b["lat_min"]), (b["lon_max"], b["lat_min"]),
                   (b["lon_max"], b["lat_max"]), (b["lon_min"], b["lat_max"])]

        def perimeter_pos(p):
            lon_min, lon_max = b["lon_min"], b["lon_max"]
            lat_min, lat_max = b["lat_min"], b["lat_max"]
            if abs(p[1] - lat_min) < 2e-4:
                return p[0] - lon_min
            if abs(p[0] - lon_max) < 2e-4:
                return (lon_max - lon_min) + (p[1] - lat_min)
            if abs(p[1] - lat_max) < 2e-4:
                return (lon_max - lon_min) + (lat_max - lat_min) + (lon_max - p[0])
            return 2 * (lon_max - lon_min) + (lat_max - lat_min) + (lat_max - p[1])

        per = 2 * ((b["lon_max"] - b["lon_min"]) + (b["lat_max"] - b["lat_min"]))
        s0, s1 = perimeter_pos(p_from), perimeter_pos(p_to)
        cw, ccw = [], []
        pos = s0
        pts_cw = [p_from]
        for c in corners * 3:
            cp = perimeter_pos(c)
            if s0 < s1:
                if cp > pos and cp < s1:
                    pts_cw.append(c)
            else:
                if cp > pos or cp < s1:
                    pts_cw.append(c)
        pts_cw.append(p_to)
        pts_ccw = [p_from, p_to]
        return pts_cw if len(pts_cw) <= len(pts_ccw) + 2 else pts_ccw

    fixed = []
    for c in open_chains:
        if on_edge(c[0]) and on_edge(c[-1]):
            ring = c + edge_path(c[-1], c[0])
        else:
            ring = c + [c[0]]
        fixed.append(ring)
    rings.extend(fixed)
    return rings


def classify_rings(rings, grid):
    """以 GEBCO 陆地掩膜判别环: land(陆地) / water(水域空洞)。"""
    pts = np.array([(p[1], p[0]) for p in grid["points"]])   # (lon, lat) 与环一致
    elev = np.array([p[2] for p in grid["points"]])
    out = []
    for r in rings:
        arr = np.array(r)
        path = Path(arr)
        inside = path.contains_points(pts, radius=1e-6)
        if inside.sum() < 3:
            frac = 0.5
        else:
            frac = (elev[inside] > 0).mean()
        out.append({"ring": r, "kind": "land" if frac >= 0.5 else "water"})
    return out


def build_coast_rings(coast, grid):
    """用平面多边形化重建岸线环: 裁剪 -> 去重 -> 加图廓边 -> polygonize -> 分类.

    比"开放链按端点拼接"稳健: 多条海岸线在端点处被错误串成一个自相交环时,
    会把水道也填成陆地(ArcGIS 里表现为一条米黄带压住航道)。这里把海岸线
    与图廓边一起做多边形化, 得到互不重叠的面, 再按 GEBCO 高程判陆/水。
    """
    from shapely.geometry import LineString, box
    from shapely.ops import unary_union, polygonize

    b = config.BBOX
    rect = box(b["lon_min"], b["lat_min"], b["lon_max"], b["lat_max"])

    raw = []
    for e in coast["elements"]:
        tags = e.get("tags", {})
        if e["type"] == "way" and e.get("geometry"):
            if tags.get("natural") in ("coastline", "land"):
                pts = [(g["lon"], g["lat"]) for g in e["geometry"]]
                if len(pts) >= 2:
                    raw.append(pts)
        elif e["type"] == "relation":
            for m in e.get("members", []):
                if m.get("role") == "outer" and m.get("geometry"):
                    pts = [(g["lon"], g["lat"]) for g in m["geometry"]]
                    if len(pts) >= 2:
                        raw.append(pts)

    seen = set()
    lines = []
    for pts in raw:
        geom = LineString(pts).intersection(rect)
        if geom.is_empty:
            continue
        parts = ([geom] if geom.geom_type == "LineString"
                 else list(geom.geoms) if geom.geom_type == "MultiLineString"
                 else [])
        for part in parts:
            cpts = [(round(x, 7), round(y, 7)) for x, y in part.coords]
            if len(cpts) < 2:
                continue
            key, rkey = tuple(cpts), tuple(reversed(cpts))
            if key in seen or rkey in seen:
                continue
            seen.add(key)
            lines.append(LineString(cpts))
    if not lines:
        return []

    faces = [f for f in polygonize(unary_union(lines + [rect.boundary]))
             if f.area > 1e-9]

    pts = np.array([(p[1], p[0]) for p in grid["points"]])  # (lon, lat)
    elev = np.array([p[2] for p in grid["points"]])
    out = []
    for f in faces:
        inside = Path(np.array(f.exterior.coords)).contains_points(pts, radius=1e-6)
        frac = (elev[inside] > 0).mean() if inside.sum() >= 3 else 0.5
        kind = "land" if frac >= 0.5 else "water"
        out.append({"kind": kind,
                    "ring": [[round(x, 6), round(y, 6)]
                             for x, y in f.exterior.coords]})
        # 面内孔洞按相反类型单独成环, 供"陆地减水域"与填色使用
        for hole in f.interiors:
            out.append({"kind": "water" if kind == "land" else "land",
                        "ring": [[round(x, 6), round(y, 6)]
                                 for x, y in hole.coords]})
    return out


# =============================================================== 水深/等深线
def build_soundings(grid, land_rings):
    """GEBCO -> 水深点; 剔除陆地环内点; 相邻异常浅点标特殊水深。"""
    from shapely.geometry import Point, Polygon

    pts = [(p[1], p[0], -p[2]) for p in grid["points"] if p[2] < 0]  # (lon, lat, 水深)
    # 0.0015°(~160m) 缓冲: 海岸线与 GEBCO 450m 网格不完全重合,
    # 边界上的点会被 QA 的射线法判为落陆, 这里提前剔除
    land_polys = [Polygon(r["ring"]).buffer(0.0015)
                  for r in land_rings
                  if r["kind"] == "land" and len(r["ring"]) >= 4]
    out = []
    for lon, lat, depth in pts:
        p = Point(lon, lat)
        if any(poly.contains(p) for poly in land_polys):
            continue
        out.append({"lon": lon, "lat": lat, "depth": round(depth, 1),
                    "reliable": True, "special": False})
    # 特殊水深: 明显浅于周围(浅 20% 以上)
    by_pos = {(round(s["lon"], 3), round(s["lat"], 3)): s for s in out}
    for s in out:
        nb = []
        for dlat in (-0.005, 0, 0.005):
            for dlon in (-0.005, 0, 0.005):
                k = (round(s["lon"] + dlat, 3), round(s["lat"] + dlon, 3))
                if k in by_pos and by_pos[k] is not s:
                    nb.append(by_pos[k]["depth"])
        if nb and s["depth"] < 0.8 * (sum(nb) / len(nb)):
            s["special"] = True
    return out


def build_contours(grid, levels):
    """网格等值线提取(无显示后端)。"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    lats = sorted({p[0] for p in grid["points"]})
    lons = sorted({p[1] for p in grid["points"]})
    Z = np.full((len(lats), len(lons)), np.nan)
    li = {v: i for i, v in enumerate(lats)}
    lj = {v: i for i, v in enumerate(lons)}
    for la, lo, el in grid["points"]:
        Z[li[la], lj[lo]] = -el          # 水深为正, 陆地为负
    X, Y = np.meshgrid(lons, lats)

    fig, ax = plt.subplots()
    cs = ax.contour(X, Y, Z, levels=levels)
    result = []
    for i, lv in enumerate(levels):
        segs = [s.tolist() for s in cs.allsegs[i]]
        result.append({"level": lv,
                       "paths": [[[round(x, 5), round(y, 5)] for x, y in seg]
                                 for seg in segs if len(seg) > 2]})
    plt.close(fig)
    return result


# =============================================================== 派生图层
# 用户重点关心的 深水航道 / 浅滩 / 禁锚区 在公开数据源里通常没有成图数据。
# 这里的做法: 只从已有公开数据派生(GEBCO 网格 + OSM 管线), 每一项都标明
# 来源与"派生/推断"字样, 绝不凭空编造坐标。
def _grid_arrays(grid):
    lats = sorted({p[0] for p in grid["points"]})
    lons = sorted({p[1] for p in grid["points"]})
    Z = np.full((len(lats), len(lons)), np.nan)
    li = {v: i for i, v in enumerate(lats)}
    lj = {v: i for i, v in enumerate(lons)}
    for la, lo, el in grid["points"]:
        Z[li[la], lj[lo]] = -el
    return lats, lons, Z


def _polygons_between(lats, lons, Z, lo, hi, min_area=1.5e-4, keep=8):
    """水深落在 (lo, hi] 的水域 -> 多边形(按面积降序, 只留较大块)。"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    mask = ((Z > lo) & (Z <= hi)).astype(float)
    if not mask.any():
        return []
    X, Y = np.meshgrid(lons, lats)
    fig, ax = plt.subplots()
    cs = ax.contour(X, Y, mask, levels=[0.5])
    plt.close(fig)
    polys = []
    for seg in cs.allsegs[0]:
        if len(seg) < 4:
            continue
        ring = [[round(float(x), 5), round(float(y), 5)] for x, y in seg]
        area = abs(sum(ring[i][0] * ring[i + 1][1] - ring[i + 1][0] * ring[i][1]
                       for i in range(len(ring) - 1))) / 2.0
        if area >= min_area:
            polys.append((area, ring))
    polys.sort(key=lambda t: -t[0])
    return [p[1] for p in polys[:keep]]


def _deep_channel_axis(lats, lons, Z, min_depth=10.0, min_cells=2):
    """逐经度取 >= min_depth 水域最宽一段的中线 -> 深水航道中轴(示意)。"""
    pts = []
    for j, lon in enumerate(lons):
        col = list(Z[:, j]) + [np.nan]
        best, run = None, []
        for i, v in enumerate(col):
            if not np.isnan(v) and v >= min_depth:
                run.append(i)
            else:
                if len(run) >= min_cells and (best is None or len(run) > len(best)):
                    best = run
                run = []
        if best:
            lat = float(np.mean([lats[k] for k in best]))
            pts.append([round(lon, 5), round(lat, 5)])
    # 剔除孤立跳变(相邻采样点纬度跳 >4km, 多为网格噪声)
    out = []
    for p in pts:
        if out and abs(p[1] - out[-1][1]) > 0.04:
            continue
        out.append(p)
    return out if len(out) >= 3 else []


def _line_buffer_ring(coords, radius_m=500.0):
    """线要素两侧缓冲(局地平面近似), 返回闭合环。"""
    from shapely.geometry import LineString

    lat0 = sum(p[1] for p in coords) / len(coords)
    kx = 111320.0 * math.cos(math.radians(lat0))
    ky = 110540.0
    xy = [((p[0] - coords[0][0]) * kx, (p[1] - coords[0][1]) * ky)
          for p in coords]
    g = LineString(xy).buffer(radius_m, quad_segs=8)
    return [[round(coords[0][0] + x / kx, 5),
             round(coords[0][1] + y / ky, 5)]
            for x, y in g.exterior.coords]


def _line_length_m(coords):
    tot = 0.0
    for a, b in zip(coords[:-1], coords[1:]):
        dy = (b[1] - a[1]) * 110540.0
        dx = (b[0] - a[0]) * 111320.0 * math.cos(math.radians(a[1]))
        tot += math.hypot(dx, dy)
    return tot


def build_derived(grid, pipelines, land_rings=None):
    """公开数据派生图层: 管线 + 管线禁锚区 + 浅滩 + 深水航道中轴。"""
    out = []

    # ---- 1. 越江/海底管线(真实 OSM) + 两侧 500m 禁锚区 ----
    for e in pipelines.get("elements", []):
        g = e.get("geometry") or []
        if len(g) < 2:
            continue
        coords = [[round(p["lon"], 5), round(p["lat"], 5)] for p in g]
        length = _line_length_m(coords)
        if length < 200:            # 端头线段不单独成图
            continue
        tags = e.get("tags", {})
        name = (tags.get("name") or tags.get("name:zh")
                or ("燃气管道" if tags.get("substance") == "gas" else "越江管线"))
        out.append({
            "id": f"osm-pipe-{e['id']}", "type": "pipeline",
            "source": "OSM 越江/海底管线(公开数据)",
            "geom": {"kind": "line", "coords": coords},
            "attrs": {"name": name,
                      "substance": tags.get("substance", ""),
                      "length_km": round(length / 1000.0, 2)}})
        if length >= 300 and tags.get("location") != "bridge":
            out.append({
                "id": f"osm-pipe-buffer-{e['id']}", "type": "restricted_area",
                "source": "OSM 管线 + 两侧500m缓冲(派生)",
                "geom": {"kind": "polygon",
                         "coords": _line_buffer_ring(coords, 500.0)},
                "attrs": {"name": "管线保护区",
                          "note": "两侧各500m禁锚"}})

    lats, lons, Z = _grid_arrays(grid)

    # ---- 2. 浅滩: 水深 <=5m 的成片水域(与 5m 等深线一致) ----
    # GEBCO 450m 粗差常把浅水块压到 OSM 陆域上, 这里用陆域多边形裁一刀。
    from shapely.geometry import Polygon as _SPoly
    from shapely.ops import unary_union as _un

    land_geom = None
    for r in (land_rings or []):
        if r["kind"] != "land" or len(r["ring"]) < 4:
            continue
        try:
            g = _SPoly(r["ring"]).buffer(0)
        except Exception:  # noqa: BLE001
            continue
        land_geom = g if land_geom is None else _un([land_geom, g])

    n_lab = 0
    for ring in _polygons_between(lats, lons, Z, 0.0, 5.0):
        pts = ring
        if land_geom is not None:
            try:
                g = _SPoly(ring).buffer(0).difference(land_geom)
                if g.is_empty:
                    continue
                if g.geom_type == "MultiPolygon":
                    g = max(g.geoms, key=lambda p: p.area)
                if g.area < 1.5e-4:
                    continue
                pts = [[round(x, 5), round(y, 5)] for x, y in g.exterior.coords]
            except Exception:  # noqa: BLE001
                pts = ring
        out.append({
            "id": f"gebbox-shoal-{n_lab}", "type": "shoal",
            "source": "GEBCO 网格派生(<=5m)",
            "geom": {"kind": "polygon", "coords": pts},
            "attrs": {"name": "浅滩", "max_depth_m": 5,
                      "label": n_lab < 2}})
        n_lab += 1

    # ---- 3. 深水航道中轴: >=10m 水域的中线(示意, 非实测航道轴线) ----
    axis = _deep_channel_axis(lats, lons, Z, min_depth=10.0)
    if axis:
        out.append({
            "id": "gebbox-deep-channel", "type": "deep_channel",
            "source": "GEBCO 网格派生(>=10m 中轴, 示意)",
            "geom": {"kind": "line", "coords": axis},
            "attrs": {"name": "深水航道", "min_depth_m": 10}})
    return out


# =============================================================== 航标映射
_CN_COLOUR = {"red": "红", "green": "绿", "white": "白", "yellow": "黄",
              "blue": "蓝", "orange": "橙", "black": "黑"}


def _cn_colour(v):
    """OSM 灯色 -> GB 注记用中文。"""
    if not v:
        return ""
    return "/".join(_CN_COLOUR.get(p.strip(), p) for p in str(v).split(";"))


def map_seamarks(seamarks):
    """OpenSeaMap seamark:* -> GB 12319 要素。"""
    feats = []
    for e in seamarks["elements"]:
        t = e.get("tags", {})
        stype = t.get("seamark:type")
        if e["type"] == "node":
            coord = [e["lon"], e["lat"]]
        elif e.get("geometry"):
            gl = e["geometry"]
            coord = [sum(g["lon"] for g in gl) / len(gl),
                     sum(g["lat"] for g in gl) / len(gl)]
        else:
            continue

        f = {"id": f"osm-{e['type']}-{e.get('id', len(feats))}",
             "source": "OpenSeaMap(公开数据)", "geom": {"kind": "point",
             "coords": coord}, "attrs": {}}

        if stype == "buoy_lateral":
            cat = t.get("seamark:buoy_lateral:category", "port")
            colour = t.get("seamark:buoy_lateral:colour", "red")
            shape = t.get("seamark:buoy_lateral:shape", "pillar")
            f["type"] = "buoy_lateral"
            f["attrs"] = {
                "side": "port" if cat == "port" else "starboard",
                "shape": shape,
                "colour": {"red": "红", "green": "绿"}.get(colour, colour),
                "name": t.get("seamark:name", ""),
                "light_character": t.get("seamark:light:character"),
                "light_colour": t.get("seamark:light:colour", "").replace("red", "红").replace("green", "绿").replace("white", "白"),
                "light_period": t.get("seamark:light:period"),
                "light_group": t.get("seamark:light:group"),
            }
        elif stype == "beacon_special_purpose":
            f["type"] = "beacon_special"
            f["attrs"] = {
                "name": t.get("seamark:name", ""),
                "colour": t.get("seamark:beacon_special_purpose:colour", "yellow"),
                "light_character": t.get("seamark:light:character"),
                "light_colour": t.get("seamark:light:colour", "").replace("yellow", "黄"),
                "light_period": t.get("seamark:light:period"),
                "light_group": t.get("seamark:light:group"),
            }
        elif stype == "virtual_aton":
            f["type"] = "virtual_aton"
            f["attrs"] = {
                "name": t.get("seamark:name", ""),
                "category": t.get("seamark:virtual_aton:category", ""),
                "note": "AIS 虚拟航标",
            }
        elif stype == "anchorage":
            f["type"] = "anchorage"
            f["geom"] = {"kind": "line",
                         "coords": [[g["lon"], g["lat"]] for g in e["geometry"]]}
            f["attrs"] = {"name": t.get("seamark:name", "锚地")}
        elif stype == "separation_line":
            f["type"] = "separation_zone"
            f["geom"] = {"kind": "line",
                         "coords": [[g["lon"], g["lat"]] for g in e["geometry"]]}
            f["attrs"] = {"name": "分道通航制分隔线"}
        elif stype == "wreck":
            cat = t.get("seamark:wreck:category", "")
            depth = t.get("seamark:wreck:depth")
            if cat in ("hull_showing", "superstructure"):
                f["type"] = "wreck_superstructure"
            elif depth:
                f["type"] = "wreck_known_depth"
            else:
                f["type"] = "wreck_dangerous"
            f["attrs"] = {"name": t.get("seamark:name") or "沉船",
                          "depth": float(depth) if depth else None,
                          "category": cat,
                          "note": t.get("source", ""),
                          "dangerous": True}
        elif stype == "light_major":
            f["type"] = "lighthouse"
            f["attrs"] = {"name": t.get("name") or t.get("seamark:name") or "灯塔",
                          "light_character": t.get("seamark:light:character"),
                          "light_period": t.get("seamark:light:period"),
                          "light_colour": _cn_colour(t.get("seamark:light:colour")),
                          "height": t.get("seamark:light:height"),
                          "range": t.get("seamark:light:range")}
        elif stype == "light_minor":
            f["type"] = "beacon"
            f["attrs"] = {"name": t.get("name") or t.get("seamark:name") or "灯桩",
                          "light_character": t.get("seamark:light:character"),
                          "light_period": t.get("seamark:light:period"),
                          "light_colour": _cn_colour(t.get("seamark:light:colour")),
                          "height": t.get("seamark:light:height"),
                          "range": t.get("seamark:light:range")}
        elif stype == "buoy_special_purpose":
            f["type"] = "beacon_special"
            f["attrs"] = {"name": t.get("seamark:name") or "专用标",
                          "note": "专用标(黄色浮标)",
                          "colour": "黄",
                          "light_character": t.get("seamark:light:character"),
                          "light_colour": _cn_colour(
                              t.get("seamark:light:colour") or "yellow"),
                          "light_period": t.get("seamark:light:period"),
                          "light_group": t.get("seamark:light:group")}
        elif stype == "mooring":
            # 系船浮筒不发光, 不作灯标出图(避免灯质注记缺项), 仅保留属性
            f["type"] = "seamark_other"
            f["attrs"] = {"name": t.get("seamark:name") or "系船浮筒",
                          "note": "系船浮筒(不发光)"}
        else:
            f["type"] = "seamark_other"
            f["attrs"] = {"name": t.get("seamark:name", stype)}
        feats.append(f)
    return feats


# =============================================================== 演示要素
DEMO_FEATURES = [
    # ---- 航行障碍物: 礁石(模拟航保通告解析结果) ----
    {"id": "demo-rock-1", "type": "rock_exposed", "source": "演示要素(通告解析)",
     "geom": {"kind": "point", "coords": [122.0870, 30.2020]},
     "attrs": {"name": "青鱼礁", "height": 4.2}},
    {"id": "demo-rock-2", "type": "rock_drying", "source": "演示要素(通告解析)",
     "geom": {"kind": "point", "coords": [122.0925, 30.2085]},
     "attrs": {"name": "牛轭礁", "drying_height": 1.8}},
    {"id": "demo-rock-3", "type": "rock_awash", "source": "演示要素(通告解析)",
     "geom": {"kind": "point", "coords": [122.0985, 30.2150]},
     "attrs": {"name": "无名适淹礁"}},
    {"id": "demo-rock-4", "type": "rock_covered", "source": "演示要素(通告解析)",
     "geom": {"kind": "point", "coords": [122.1060, 30.2210]},
     "attrs": {"name": "暗礁(深度不明)", "depth": None, "dangerous": True}},
    {"id": "demo-rock-5", "type": "rock_covered", "source": "演示要素(通告解析)",
     "geom": {"kind": "point", "coords": [122.1145, 30.2255]},
     "attrs": {"name": "已知深度暗礁", "depth": 3.6, "dangerous": True}},
    # ---- 沉船(与真实虚拟航标 ZD 66395 WRECK 对应) ----
    {"id": "demo-wreck-1", "type": "wreck_dangerous", "source": "演示要素(通告解析)",
     "geom": {"kind": "point", "coords": None},    # 建模时置于虚拟航标位置
     "attrs": {"name": "ZD 66395 沉船(钢质)", "note": "深度不明, 危险"}},
    {"id": "demo-wreck-2", "type": "wreck_known_depth", "source": "演示要素(通告解析)",
     "geom": {"kind": "point", "coords": [122.1245, 30.2095]},
     "attrs": {"name": "沉船(木质渔船)", "depth": 12.4}},
    {"id": "demo-wreck-3", "type": "wreck_superstructure", "source": "演示要素(通告解析)",
     "geom": {"kind": "point", "coords": [122.0745, 30.2135]},
     "attrs": {"name": "沉船(部分露出)", "drying": 1.2}},
    # ---- 助航标志(演示) ----
    {"id": "demo-light-1", "type": "lighthouse", "source": "演示要素(通告解析)",
     "geom": {"kind": "point", "coords": [122.1150, 30.1960], "on_land": True},
     "attrs": {"name": "大牛山灯塔", "light_character": "闪(2)",
               "light_period": 10, "height": 87, "range": 18, "colour": "白"}},
    {"id": "demo-light-2", "type": "beacon", "source": "演示要素(通告解析)",
     "geom": {"kind": "point", "coords": [122.1960, 30.2210], "on_land": True},
     "attrs": {"name": "长涂嘴灯桩", "light_character": "明暗红",
               "light_period": 6, "height": 12, "range": 8, "colour": "红"}},
    {"id": "demo-buoy-1", "type": "buoy_lateral", "source": "演示要素(通告解析)",
     "geom": {"kind": "point", "coords": [122.1320, 30.1985]},
     "attrs": {"side": "port", "shape": "can", "colour": "红",
               "name": "1号灯浮", "light_character": "闪红",
               "light_period": 3, "light_colour": "红"}},
    # ---- 面/线状: GB 12319-2022 新增与常见要素 ----
    {"id": "demo-windfarm", "type": "wind_farm", "source": "演示要素(通告解析)",
     "geom": {"kind": "polygon", "coords": [
         [122.1755, 30.2560], [122.2130, 30.2560],
         [122.2130, 30.2680], [122.1755, 30.2680]]},
     "attrs": {"name": "海上风电场(演示)", "turbines": 6}},
    {"id": "demo-pipeline", "type": "pipeline", "source": "演示要素(通告解析)",
     "geom": {"kind": "line", "coords": [
         [122.0720, 30.2350], [122.1150, 30.2280], [122.1600, 30.2225]]},
     "attrs": {"name": "海底输油管线", "note": "两侧各500m禁锚"}},
    {"id": "demo-channel", "type": "dredged_channel", "source": "演示要素(通告解析)",
     "geom": {"kind": "line", "coords": [
         [122.0880, 30.2160], [122.1320, 30.2075], [122.1740, 30.2035]]},
     "attrs": {"name": "主航道", "dredged_depth": 8.5, "width_m": 200}},
    {"id": "demo-restricted", "type": "restricted_area", "source": "演示要素(通告解析)",
     "geom": {"kind": "polygon", "coords": [
         [122.0700, 30.2385], [122.1180, 30.2315], [122.1160, 30.2270],
         [122.0690, 30.2335]]},
     "attrs": {"name": "禁锚区", "note": "海底管线两侧"}},
    # ---- 底质采样点 / 高程点 ----
    {"id": "demo-bot-1", "type": "bottom_sample", "source": "演示要素(通告解析)",
     "geom": {"kind": "point", "coords": [122.1150, 30.2150]}, "attrs": {"code": "soM"}},
    {"id": "demo-bot-2", "type": "bottom_sample", "source": "演示要素(通告解析)",
     "geom": {"kind": "point", "coords": [122.1700, 30.2330]}, "attrs": {"code": "cS"}},
    {"id": "demo-bot-3", "type": "bottom_sample", "source": "演示要素(通告解析)",
     "geom": {"kind": "point", "coords": [122.0980, 30.2480]}, "attrs": {"code": "S/M"}},
    {"id": "demo-hgt-1", "type": "height_point", "source": "演示要素(通告解析)",
     "geom": {"kind": "point", "coords": [122.1350, 30.2050], "on_land": True},
     "attrs": {"height": 186}},
]


def build_demo_features(grid, seamark_feats):
    """演示要素 + 坐标修正: 水域要素自动吸附到最近水面网格。
    只保留落在当前图幅内的演示要素(换图幅后自动清空岱山演示要素)。"""
    if not config.DEMO_FEATURES_ENABLED:
        print("  演示要素: 按任务书不启用(使用公开数据)")
        return []
    b = config.BBOX

    def in_bbox(coords):
        return (b["lon_min"] <= coords[0] <= b["lon_max"]
                and b["lat_min"] <= coords[1] <= b["lat_max"])

    elev_map = {(round(p[0], 3), round(p[1], 3)): p[2] for p in grid["points"]}

    def nearest_water(lon, lat):
        best, bd = None, 1e9
        for (la, lo), el in elev_map.items():
            if el < 0:
                d = (la - lat) ** 2 + (lo - lon) ** 2
                if d < bd:
                    bd, best = d, (lo, la)
        return best or (lon, lat)

    def nearest_land(lon, lat):
        best, bd = None, 1e9
        for (la, lo), el in elev_map.items():
            if el > 0:
                d = (la - lat) ** 2 + (lo - lon) ** 2
                if d < bd:
                    bd, best = d, (lo, la)
        return best or (lon, lat)

    out = []
    va = next((f for f in seamark_feats if f["type"] == "virtual_aton"), None)
    skipped = 0
    for f in DEMO_FEATURES:
        c = f["geom"].get("coords")
        if c:
            rep = c if f["geom"]["kind"] == "point" else c[0]
            if not in_bbox(rep):
                skipped += 1
                continue
        g = json.loads(json.dumps(f))          # deep copy
        if g["type"] == "wreck_dangerous" and g["geom"]["coords"] is None:
            if va:
                g["geom"]["coords"] = list(va["geom"]["coords"])
            else:
                g["geom"]["coords"] = nearest_water(122.12, 30.215)
        c = g["geom"]["coords"]
        if g["geom"]["kind"] == "point":
            lon, lat = c
            if g["geom"].get("on_land"):
                el = elev_map.get((round(lat, 3), round(lon, 3)))
                if el is None or el < 0:
                    lon, lat = nearest_land(lon, lat)
                    g["geom"]["coords"] = [lon, lat]
                # 陆地高程以 GEBCO 实测值回填
                el2 = elev_map.get((round(lat, 3), round(lon, 3)))
                if g["type"] == "height_point" and el2 and el2 > 0:
                    g["attrs"]["height"] = round(el2)
            else:
                el = elev_map.get((round(lat, 3), round(lon, 3)))
                if el is not None and el > 0:
                    lon, lat = nearest_water(lon, lat)
                    g["geom"]["coords"] = [lon, lat]
        out.append(g)
        if g["geom"]["kind"] == "point":
            loc = f"({g['geom']['coords'][0]:.4f}, {g['geom']['coords'][1]:.4f})"
        else:
            loc = f"[{g['geom']['kind']} x{len(g['geom']['coords'])}]"
        print(f"  {g['id']:<16} {g['type']:<20} {loc}")
    if skipped:
        print(f"  (图幅外演示要素已剔除: {skipped} 个)")
    return out


# =============================================================== 主流程
def main():
    grid = load("gebco_grid.json")
    coast = load("osm_coast.json")
    seamarks = load("osm_seamarks.json")
    try:
        pipelines = load("osm_pipelines.json")
    except Exception:  # noqa: BLE001
        pipelines = {"elements": []}

    print("[build] 岸线拓扑重建 ...")
    ring_info = build_coast_rings(coast, grid)
    if not ring_info:
        # 极端情况下(海岸线缺失)回退旧逻辑, 至少保证流程可跑
        rings = assemble_coastline(coast)
        ring_info = classify_rings(rings, grid)
    n_land = sum(1 for r in ring_info if r["kind"] == "land")
    print(f"  环 {len(ring_info)} 个 (陆地 {n_land})")

    print("[build] 水深点 ...")
    soundings = build_soundings(grid, ring_info)
    print(f"  水深点 {len(soundings)}")

    print("[build] 等深线 ...")
    levels = [5, 10, 20, 30, 50]
    safety = config.CHART["safety_depth_m"]
    if safety not in levels:            # 安全水深必须有自己的等深线(质检 G12)
        levels = sorted(levels + [safety])
    contours = build_contours(grid, levels)
    print(f"  等深线层 {len(contours)}")

    print("[build] 航标映射 ...")
    aids = map_seamarks(seamarks)
    print(f"  公开航标 {len(aids)}")

    print("[build] 演示要素 ...")
    demo = build_demo_features(grid, aids)
    print(f"  演示要素 {len(demo)}")

    print("[build] 派生图层(管线禁锚/浅滩/深水航道) ...")
    derived = build_derived(grid, pipelines, ring_info)
    print(f"  派生要素 {len(derived)}")

    model = {
        "meta": {
            "bbox": config.BBOX,
            "chart": config.CHART,
            "sources": config.DATA_SOURCES,
            "built_at": grid.get("fetched_at"),
            "note": ("水深/岸线/航标/管线为公开数据; 深水航道中轴、浅滩范围、"
                     "管线禁锚区为公开数据派生(推断, 图面已注明); "
                     "正式航海图须用海道测量实测数据"),
        },
        "rings": [{"kind": r["kind"], "ring": [[round(x, 5), round(y, 5)]
                   for x, y in r["ring"]]} for r in ring_info],
        "soundings": soundings,
        "contours": contours,
        "aids": aids,
        "derived": derived,
        "demo": demo,
        "grid": {"lats": sorted({p[0] for p in grid["points"]}),
                 "lons": sorted({p[1] for p in grid["points"]}),
                 "z": [[-p[2] for p in grid["points"] if p[0] == la]
                       for la in sorted({p[0] for p in grid["points"]})]},
    }
    # 数据置信度分层: 给每个要素/水深/等深线打 source 对应的 confidence,
    # 并在 meta.data_quality 写入图面声明(网页/静态图/ArcGIS/GeoJSON 共用)。
    import confidence
    confidence.annotate(model)

    # 落盘前断言: G6/G12/G16/G17/G18 中能脱离渲染产物判定的门先跑一遍。
    # FAIL 则不写 features.json, 避免把错误模型传播到后续 7 个阶段。
    import preflight_gates
    preflight_gates.run(model, strict=True)

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(model, f, ensure_ascii=False)
    print(f"\n[build] 要素模型 -> {OUT}")
    return model


if __name__ == "__main__":
    main()
