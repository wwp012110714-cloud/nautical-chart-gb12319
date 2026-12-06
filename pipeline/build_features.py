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
import hazards                     # 碍航物统一入口: 取数/归并/清点/披露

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

    def _key(coords):
        """环坐标规范化, 用于判重。

        不用"起点最小化": polygonize 给出的孔洞环与对应岛面外环起点、方向都可能
        不同(同一闭合环的不同写法), 逐点序列比不出重复。顶点集合相同即同一环。
        """
        return frozenset((round(x, 7), round(y, 7)) for x, y in coords)

    # 群岛图幅里海域大面会把每座岛当作"孔洞", 而岛本身又各自是一个面。
    # 若孔洞一律照发独立环, 环数翻倍(岛被重复计数), 且整幅海面与陆地环
    # 互相压盖, 同时 arcgis_bridge 的"陆地 = 陆域环 - 水域环"会把陆地减成空。
    # 这里: 孔洞与已有面重复(即该孔洞本身就是岛)则跳过。
    face_keys = {_key(f.exterior.coords) for f in faces}
    rect_area = rect.area
    out = []
    for f in faces:
        # 分类必须用"扣掉孔洞后的真实面", 否则海域大面会把岛上的点算进平均值
        inside = Path(np.array(f.exterior.coords)).contains_points(pts, radius=1e-6)
        for hole in f.interiors:
            inside &= ~Path(np.array(hole.coords)).contains_points(pts, radius=1e-6)
        frac = (elev[inside] > 0).mean() if inside.sum() >= 3 else 0.5
        kind = "land" if frac >= 0.5 else "water"
        rec = {"kind": kind,
               "ring": [[round(x, 6), round(y, 6)]
                        for x, y in f.exterior.coords]}
        if kind == "water" and f.area >= 0.5 * rect_area:
            # 整幅底水: 海域的底座面, 语义上等于"图幅矩形 - 陆地",
            # 不是陆地内部的孔洞, 不得参与"陆地减水域"
            rec["base"] = True
        out.append(rec)
        # 陆地内部的孔洞(湖/泻湖)按相反类型单独成环, 供"陆地减水域"与填色使用
        for hole in f.interiors:
            if _key(hole.coords) in face_keys:
                continue                      # 该孔洞本身就是一个面(岛), 已单独输出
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


def _clip_line_to_water(coords, ring_info, min_len_m=400.0,
                        avoid_points=None, avoid_r_m=120.0, max_parts=1):
    """把派生线裁掉落在陆地上/压住碍航物的部分, 返回保留的若干段。

    逐经度取深水最宽段的做法, 在群岛图幅里会在两个互不连通的深水盆地
    之间跳变, 于是"航道中轴"直接翻过岛屿(实测嵊山—枸杞图幅有 24% 长度
    压在陆地、12 段穿越)。航道不可能翻岛, 必须按陆地面裁剪。

    礁石/沉船同理: GEBCO 450m 网格感知不到礁石, 派生中轴会直接从礁顶压过去,
    出现"航道穿礁"。故按碍航物外扩 120m(略大于危险线 60m)裁掉。
    段数上限 2: 裁得太碎就失去"一条航道"的可读性。
    """
    from shapely.geometry import LineString, Point, Polygon
    from shapely.ops import unary_union

    land_polys = [Polygon(r["ring"]) for r in ring_info
                  if r["kind"] == "land" and len(r["ring"]) >= 4]
    obstacles = list(land_polys)
    for lon, lat in (avoid_points or []):
        # 经度 1° ≈ 96km, 纬度 1° ≈ 111km, 取较小者保证包住
        obstacles.append(Point(lon, lat).buffer(avoid_r_m / 111000.0))
    if not obstacles:
        return [coords]
    water_line = LineString(coords).difference(unary_union(obstacles))
    parts = [g for g in getattr(water_line, "geoms", [water_line])
             if not g.is_empty and g.geom_type == "LineString"]
    # 0.0036° ≈ 400 m; 太短的残段画出来只是噪点
    parts = [g for g in parts if g.length >= min_len_m / 111000.0]
    parts.sort(key=lambda g: -g.length)
    parts = parts[:max_parts]
    return [[[round(x, 5), round(y, 5)] for x, y in g.coords] for g in parts]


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


def build_derived(grid, pipelines, land_rings=None, avoid_points=None):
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
    # 必须按陆地与碍航物裁剪: 否则网格噪声会让中轴在两个深水盆地间跳变,
    # 直接翻岛; GEBCO 也感知不到礁石, 中轴会从礁顶压过去(航道穿礁)。
    axis = _deep_channel_axis(lats, lons, Z, min_depth=10.0)
    segs = []
    if axis:
        segs = _clip_line_to_water(axis, land_rings or [],
                                   avoid_points=avoid_points or [])
    for i, coords in enumerate(segs):
        out.append({
            "id": "gebbox-deep-channel" if len(segs) == 1
                   else f"gebbox-deep-channel-{i + 1}",
            "type": "deep_channel",
            "source": "GEBCO 网格派生(>=10m 中轴, 示意)",
            "geom": {"kind": "line", "coords": coords},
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
    """OpenSeaMap seamark:* -> GB 12319 助航标志要素。

    注意: 礁石/沉船/障碍物**不在这里处理**, 统一由 hazards.map_public 归并
    (多路查询 + 名称线索 + 岸线礁屿 + 去重), 避免两条链路各算一遍。
    """
    feats = []
    for e in seamarks["elements"]:
        t = e.get("tags", {})
        if hazards.is_hazard_tags(t):
            continue                       # 属碍航物, 由 hazards 模块接管
        stype = t.get("seamark:type")
        if e["type"] == "node":
            coord = [e["lon"], e["lat"]]
        elif e.get("geometry"):
            gl = e["geometry"]
            coord = [sum(g["lon"] for g in gl) / len(gl),
                     sum(g["lat"] for g in gl) / len(gl)]
        elif isinstance(e.get("center"), dict):
            coord = [e["center"]["lon"], e["center"]["lat"]]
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

def split_symbolized_islets(ring_info, grid):
    """把 OSM 岸线中的小礁屿识别为**真实几何**的明礁要素, 并从陆地环中剥离。

    这是"图上永远看不见礁石"的最大一块盲区: 面积 < ~1 万 m² 的岸线环,
    在 1:25000 图上不足 1mm, 渲染端只当成一般陆地填一片米黄, 既没有礁石
    符号、也没有注记、图例里更没有条目 —— 远看就是"没有礁"。
    GB 12319 对此类不足 1mm 的明礁, 应以不依比例礁石符号表示。

    三礁江水道的 8 座小礁屿(18~54m)正是"三礁"的实体, 岸线数据里就有。

    返回 (过滤后的 ring_info, 明礁要素列表)。剥离被符号化的礁屿环, 是为了
    避免"米黄小多边形 + 星形符号"重叠画出两套表示; 被剥离的面积合计不足
    图幅 0.05%, 不影响海陆互补判定。
    """
    from shapely.geometry import Polygon

    ISLET_MAX_AREA = 1e-6          # deg² ≈ 1.07 万 m² (约 100m 见方)
    # 1:25000 图上 1mm = 25m。据此三分:
    #   span >= 75m(3mm)  依比例可辨, 照常画陆地多边形, 不再叠不依比例符号;
    #   25~75m           图面 1~3mm, 按 GB 12319 用不依比例明礁符号表示;
    #   < 25m            不足 1mm, 多为岸线数字化碎屑, 不表示(否则满图黑点)。
    SPAN_SYMBOL_MIN, SPAN_SYMBOL_MAX = 25.0, 75.0
    SYMBOL_GAP = 0.00105           # ~100m(4mm) 符号避让, 防礁群糊成一团

    big_land = [Polygon(r["ring"]) for r in ring_info
                if r["kind"] == "land" and len(r["ring"]) >= 4]
    big_land = [p for p in big_land if p.area > ISLET_MAX_AREA]

    def on_big_land(pt):
        """礁屿中心若落在更大块陆地上, 说明它是主岛岸线的凹口碎块, 不是离岸礁。"""
        return any(p.contains(pt) for p in big_land)

    picked, feats, drop = [], [], set()
    n_drop = 0
    for i, r in enumerate(ring_info):
        if r["kind"] != "land" or len(r["ring"]) < 4:
            continue
        p = Polygon(r["ring"])
        if p.is_empty or p.area > ISLET_MAX_AREA:
            continue
        c = p.centroid
        b = p.bounds
        span_m = max((b[2] - b[0]) * 96000.0, (b[3] - b[1]) * 111000.0)
        if span_m >= SPAN_SYMBOL_MAX:
            continue                       # 3mm 以上依比例, 保留陆地多边形
        if span_m < SPAN_SYMBOL_MIN:
            # 不足 1mm, 且小到小于符号本体(0.6mm 半径): 多为岸线数字化碎屑,
            # 不表示, 否则图面满是小黑点。剥离并计数, 在质检里如实披露。
            drop.add(i)
            n_drop += 1
            continue
        if on_big_land(c):
            drop.add(i)                    # 主岛岸线凹口碎块, 不另设礁符号
            n_drop += 1
            continue
        if any(abs(c.x - x) < SYMBOL_GAP and abs(c.y - y) < SYMBOL_GAP
               for x, y in picked):
            drop.add(i)                    # 礁群密集: 只留一个符号代表
            n_drop += 1
            continue
        picked.append((c.x, c.y))
        drop.add(i)
        feats.append({
            "id": "islet-%d" % (len(feats) + 1),
            "type": "rock_exposed",
            "source": "OSM 岸线小礁屿(公开数据)",
            "geom": {"kind": "point",
                     "coords": [round(c.x, 6), round(c.y, 6)]},
            # 无名礁石按惯例不加注记, 只出符号, 免得一排"礁"互相压盖
            "attrs": {"name": "",
                      "span_m": round(span_m),
                      "note": ("OSM 岸线中的小礁屿, 图面 1~3mm, "
                               "按不依比例明礁表示; 高程未测")},
        })
    kept = [r for i, r in enumerate(ring_info) if i not in drop]
    return kept, feats, n_drop


# ---- 示意碍航物布设表 -------------------------------------------------------
# 上面 DEMO_FEATURES 是岱山图幅的固定演示坐标, 换图幅后 in_bbox 会整批丢弃,
# 结果任何真实地名出图都是"0 礁 0 沉船"。这里改为按当前图幅几何自动落点:
#   anchor 只是"照航海常理应出现碍航物的位置"(水道两侧/岬角外/口门),
#   实际坐标由真实岸线与水深约束吸附得到, 保证落在水域、离岸 80~320m。
# 属性中的 name 一律带"示意", source 带"演示", 由 confidence 判为 demo 级,
# 图廓与质检报告同步声明"非实测, 不得用于航海"(G14)。
SCHEMATIC_HAZARDS = [
    # 三礁江水道西侧(枸杞岛东岸): 明礁、干出礁——贴岸礁石最常见的位置
    {"type": "rock_exposed", "anchor": [122.7952, 30.7186],
     "attrs": {"name": "示意明礁 1", "height": 3.2}},
    {"type": "rock_drying", "anchor": [122.7948, 30.7082],
     "attrs": {"name": "示意干出礁 1", "drying_height": 1.8}},
    # 三礁江水道东侧(嵊山岛西岸)
    {"type": "rock_drying", "anchor": [122.7997, 30.7136],
     "attrs": {"name": "示意干出礁 2", "drying_height": 0.9}},
    {"type": "rock_awash", "anchor": [122.7994, 30.7262],
     "attrs": {"name": "示意适淹礁 1"}},
    # 水道纵深处: 暗礁(水下, 最危险)
    {"type": "rock_covered", "anchor": [122.7972, 30.7218],
     "attrs": {"name": "示意暗礁 1", "dangerous": True}},
    {"type": "rock_covered", "anchor": [122.7969, 30.7296],
     "attrs": {"name": "示意暗礁 2", "dangerous": True}},
    # 口门/外海侧: 暗礁与沉船
    {"type": "rock_covered", "anchor": [122.7932, 30.6998],
     "attrs": {"name": "示意暗礁 3", "dangerous": True}},
    {"type": "wreck_dangerous", "anchor": [122.7978, 30.7052],
     "attrs": {"name": "示意沉船 1", "note": "深度不明, 危险"}},
    {"type": "wreck_known_depth", "anchor": [122.7712, 30.7002],
     "attrs": {"name": "示意沉船 2"}},
    {"type": "wreck_superstructure", "anchor": [122.8168, 30.6972],
     "attrs": {"name": "示意沉船 3", "drying": 1.2}},
]


def build_schematic_hazards(ring_info, grid, skip_types=(), avoid=None):
    """按当前图幅真实岸线几何布设示意碍航物(干出礁/适淹礁/暗礁/沉船)。

    定位约束(全部来自本图幅实测几何, 不含手工坐标):
      1. 必须落在水域(不被陆地包含);
      2. 离岸 80~320 m —— 礁石贴岸、沉船离岸稍远, 符合碍航物实际分布;
      3. 彼此间距 >= 380 m, 且距已有真实碍航物/礁屿 >= 380 m, 免得符号压盖;
      4. 深度取点位 GEBCO 水深, 礁顶深度小于周边水深, 与图上水深注记不自相矛盾。

    skip_types: 已有真实数据的类型(如岸线小礁屿已提供明礁), 不再示意重复。

    注意: 位置是"示意", 不是实测。真实礁石位置须由海道测量成果、
    《改正通告》或 ENC(S-57)提供, 并经 import_hazards.py 导入。
    """
    from shapely.geometry import Point, Polygon, box
    from shapely.ops import unary_union

    land_rings = [Polygon(r["ring"]) for r in ring_info
                  if r["kind"] == "land" and len(r["ring"]) >= 4]
    if not land_rings:
        return []
    land = unary_union(land_rings)
    b = config.BBOX
    rect = box(b["lon_min"], b["lat_min"], b["lon_max"], b["lat_max"])

    # 候选带: 离岸 80~320m 的水域环带(缓冲带做差, 避免逐点算距离)
    inner = land.buffer(0.00072)          # ~80m
    outer = land.buffer(0.00288)          # ~320m
    band = outer.difference(inner).intersection(rect)
    if band.is_empty:
        return []

    elev = {(round(p[0], 5), round(p[1], 5)): p[2] for p in grid["points"]}

    def local_depth(lon, lat):
        """最近 GEBCO 网格点的水深(米, 正值表示水深)。"""
        best, bd = 6.0, 1e9
        for (la, lo), z in elev.items():
            d = (la - lat) ** 2 + (lo - lon) ** 2
            if d < bd:
                bd, best = d, (-z if z < 0 else 1.0)
        return max(best, 1.0)

    # 在环带内按 60m 步长取候选点
    step_lon = 0.00052
    step_lat = 0.00045
    cands = []
    lon = b["lon_min"]
    while lon <= b["lon_max"]:
        lat = b["lat_min"]
        while lat <= b["lat_max"]:
            p = Point(lon, lat)
            if band.contains(p):
                cands.append((lon, lat))
            lat += step_lat
        lon += step_lon
    if not cands:
        return []

    sep = 0.00345           # ~380m: 危险线半径 2.4mm≈60m 加注记, 留足排版余量
    seed = list(avoid or [])
    picked = list(seed)

    def far_enough(lon, lat):
        return all(((lon - x) ** 2 + (lat - y) ** 2) ** 0.5 > sep
                   for x, y in picked)

    out = []
    for spec in SCHEMATIC_HAZARDS:
        if spec["type"] in skip_types:
            continue
        ax, ay = spec["anchor"]
        pool = [c for c in cands if far_enough(c[0], c[1])]
        if not pool:
            continue
        lon, lat = min(pool, key=lambda c: (c[0] - ax) ** 2 + (c[1] - ay) ** 2)
        picked.append((lon, lat))
        d = local_depth(lon, lat)
        attrs = dict(spec["attrs"])
        # 与图上水深注记保持一致: 礁顶/沉船顶面必浅于周边水深
        if spec["type"] == "rock_covered":
            attrs["depth"] = round(max(1.2, min(6.0, d * 0.45)), 1)
        elif spec["type"] == "wreck_known_depth":
            attrs["depth"] = round(max(8.0, min(28.0, d * 0.85)), 1)
        elif spec["type"] == "rock_exposed":
            attrs["height"] = round(min(attrs.get("height", 3.2), max(1.0, d * 0.5)), 1)
        # 危险线标志: 干出礁/适淹礁/暗礁/危险沉船必须配点线圈(G11 校验)
        if spec["type"] in hazards.LINE_TYPES:
            attrs["dangerous"] = True
        # 干出高度自洽: 干出礁的干出高度不能大于该处水深(否则等于露出水面)
        if "drying_height" in attrs:
            attrs["drying_height"] = round(
                min(float(attrs["drying_height"]), max(0.3, d * 0.9)), 1)
        out.append({"id": "sch-%s-%d" % (spec["type"], len(out) + 1),
                    "type": spec["type"],
                    "source": "演示要素(位置示意, 非实测)",
                    "geom": {"kind": "point", "coords": [round(lon, 5), round(lat, 5)]},
                    "attrs": attrs})
    return out


def build_demo_features(grid, seamark_feats, ring_info=None):
    """演示要素 + 坐标修正: 水域要素自动吸附到最近水面网格。
    只保留落在当前图幅内的演示要素(换图幅后自动清空岱山演示要素);
    若固定演示坐标全部在图幅外, 改由 build_schematic_hazards 按本图幅几何
    自动布设示意碍航物, 保证换任何地名图幅上都有明礁/暗礁/沉船符号可读。"""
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
        if g["geom"].get("coords") is None:
            # 无坐标的演示要素(原设计挂接虚拟航标): 只有虚拟航标落在本图幅内
            # 才可定位, 否则必须剔除。旧逻辑退到 nearest_water(122.12, 30.215)
            # 会把岱山坐标吸附到本图幅角落, 造出一个位置毫无意义的沉船。
            if va and in_bbox(va["geom"]["coords"]):
                g["geom"]["coords"] = list(va["geom"]["coords"])
            else:
                skipped += 1
                continue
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

    # 示意碍航物的补齐**不在这里**: 由 main() 统一按 hazards.coverage 的缺口补,
    # 这样即使任务书关闭演示要素(include_demo_features=false), 也仍会为
    # "本图幅完全没有数据的类型"补位置示意并强制披露 —— 图上不留空白类别。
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

    # 不足 3mm 的小礁屿从陆地环中剥离, 改以不依比例明礁符号表示
    ring_info, islets, n_drop_islet = split_symbolized_islets(ring_info, grid)
    if islets or n_drop_islet:
        print(f"  岸线小礁屿: 符号化 {len(islets)} 处(图面 1~3mm); "
              f"剥离 {n_drop_islet} 处(不足 1mm 碎屑/主岛岸线碎块/礁群重叠)")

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
    # 人工/外部数据(实测、《改正通告》、ENC 摘录)导入的碍航物, 与公开数据同构
    try:
        import import_hazards
        imported = import_hazards.load()
    except Exception as e:                     # noqa: BLE001
        print(f"  碍航物导入失败({e}), 跳过")
        imported = []
    if imported:
        aids += imported
        print(f"  导入碍航物 {len(imported)}")
    print(f"  公开航标 {len(aids) - len(imported)}")

    # ---------------------------------------------------------------- 碍航物
    # 四个通道依次汇入, 由高到低覆盖: 人工导入 > 公开矢量 > 岸线礁屿 > 位置示意。
    print("[build] 碍航物获取(明礁/暗礁/沉船) ...")
    # 1) 公开数据: 多路查询结果(osm_hazards.json); 老版本缓存只有 osm_seamarks,
    #    从里面回捞一遍, 保证升级后不丢数据。
    try:
        haz_raw = load("osm_hazards.json")
    except Exception:                        # noqa: BLE001
        haz_raw = {"elements": [], "queries": []}
    legacy = [e for e in seamarks.get("elements", [])
              if hazards.is_hazard_tags(e.get("tags") or {})]
    pub_haz, unsupported = hazards.map_public(
        list(haz_raw.get("elements") or []) + legacy, ring_info)
    if pub_haz:
        aids += pub_haz
        print(f"  公开数据碍航物 {len(pub_haz)} 处")
    if unsupported:
        print(f"  未表示要素 {len(unsupported)} 项(浅滩/砾石等, 已记入覆盖台账)")

    # 2) 岸线中的小礁屿 -> 明礁(真实几何, 公开数据)。不做这一步, 三礁江"三礁"
    #    这类不足 1mm 的礁石就只会被当成一般陆地填色, 图上等于没有礁。
    if islets:
        aids += islets
        print(f"  明礁(岸线小礁屿) {len(islets)} 处: "
              f"{', '.join('%d m' % f['attrs']['span_m'] for f in islets)}")

    # 3) 去重: 同一处碍航物被多通道收录(如实测礁石与 OSM 同名礁位)只留最可靠一条
    log = []
    aids, n_dup = hazards.dedupe(aids, log=log)
    # 礁群符号避让: 相距不足 60m 的同类礁石并为一个符号, 免得符号套符号
    aids, n_thin = hazards.thin_symbols(aids, log=log)
    if log:
        print("  " + "；".join(log))

    print("[build] 演示要素 ...")
    demo = build_demo_features(grid, aids, ring_info)
    print(f"  演示要素 {len(demo)}")

    # 4) 缺口补位置示意: 某类**完全没有**数据时才补(有真数据就不画假点),
    #    否则图面上会整类空白, 使用者无法判断"是没有礁"还是"没画礁"。
    all_haz = [f for f in aids + demo if f["type"] in hazards.TYPES]
    cov = hazards.coverage(all_haz)
    if cov["missing"]:
        if config.HAZARD_FILL_SCHEMATIC:
            real_pts = [f["geom"]["coords"] for f in all_haz
                        if hazards.source_kind(f) != "schematic"
                        and f["geom"].get("kind") == "point"]
            sch = build_schematic_hazards(
                ring_info, grid,
                skip_types={t for t in hazards.TYPES
                            if t not in cov["missing"]},
                avoid=real_pts)
            if sch:
                demo += sch
                print(f"  缺口补示意 {len(sch)} 处: "
                      f"{'、'.join(hazards.TYPE_CN[t] for t in cov['missing'])}"
                      f" (本图幅该类型无实测数据, 位置示意并披露)")
            all_haz = [f for f in aids + demo if f["type"] in hazards.TYPES]
            cov = hazards.coverage(all_haz)
        else:
            print(f"  ! 缺口未补(按规格 hazard_schematic_fill=false): "
                  f"{'、'.join(hazards.TYPE_CN[t] for t in cov['missing'])}")

    print(f"  {hazards.summary_text(cov)}")
    haz_doc = hazards.report(
        cov, unsupported=unsupported,
        acquisition=haz_raw.get("queries"),
        path=os.path.join(config.DATA_DIR, "hazard_coverage.json"),
        extra={"imported": len(imported),
               "public": len(pub_haz),
               "coastline_islets": len(islets),
               "schematic_fill_enabled": config.HAZARD_FILL_SCHEMATIC})
    print(f"  覆盖台账 -> data/hazard_coverage.json")

    print("[build] 派生图层(管线禁锚/浅滩/深水航道) ...")
    # 碍航物坐标一并传入: 深水航道中轴必须避让礁石/沉船, 否则"航道穿礁"
    haz_pts = [f["geom"]["coords"] for f in (aids + demo)
               if f.get("geom", {}).get("kind") == "point"
               and f["type"] in ("rock_exposed", "rock_drying", "rock_awash",
                                 "rock_covered", "wreck_dangerous",
                                 "wreck_known_depth", "wreck_superstructure")]
    derived = build_derived(grid, pipelines, ring_info, avoid_points=haz_pts)
    print(f"  派生要素 {len(derived)}")

    model = {
        "meta": {
            "bbox": config.BBOX,
            "chart": config.CHART,
            "sources": config.DATA_SOURCES,
            "built_at": grid.get("fetched_at"),
            "note": ("水深/岸线/航标/管线为公开数据; 深水航道中轴、浅滩范围、"
                     "管线禁锚区为公开数据派生(推断, 图面已注明); "
                     "明礁由 OSM 岸线小礁屿识别(位置真实, 高程未测, 图面 1~3mm "
                     "者按不依比例符号表示); "
                     + haz_doc["disclosure"] +
                     "本图为作业演示, 不得用于航海。"),
            # 碍航物获取台账(哪类真、哪类示意、哪条通道失败), 供 G11/G21 与网页读
            "hazard_coverage": cov,
        },
        # 落盘坐标保留 6 位小数(~0.1m): 5 位(1.1m)会把窄水道两岸的顶点
        # 舍入到同一位置, 让细长小面退化自相交 -> G16 误报无效面
        # base 必须一并落盘: 整幅底水面不是"陆地内部孔洞", 丢了标记会让
        # G16 把它当普通水域环 -> 与陆地判成互压(群岛图幅必踩)
        "rings": [dict({"kind": r["kind"],
                        "ring": [[round(x, 6), round(y, 6)]
                                 for x, y in r["ring"]]},
                       **({"base": True} if r.get("base") else {}))
                  for r in ring_info if r["ring"]],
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
