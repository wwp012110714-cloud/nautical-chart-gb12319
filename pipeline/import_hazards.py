# -*- coding: utf-8 -*-
"""碍航物导入 —— 把人工/外部资料变成标准 GB 要素(阶段②之前)
================================================================
背景: 明礁/干出礁/适淹礁/暗礁/沉船属海道测量成果与《改正通告》/ENC 内容,
公开数据(OSM/OpenSeaMap)在中国沿海几乎为 0。本工具是**最可靠的通道**
(高于公开数据、岸线礁屿、位置示意), 让真数据能进模型, 并自动套用
GB 12319 符号、危险线(点线圈)、干出高度注记。

支持的输入格式(自动按扩展名识别):
  .csv / .txt         表头: 名称,类型,经度,纬度,干出高度,备注 (UTF-8)
  .json / .geojson    GeoJSON FeatureCollection(Point 或任意几何取中心)
  .kml / .kmz / .shp / .gpkg / .gpx   矢量文件(经 fiona/GDAL 读取)
  .000 (S-57 ENC)     读 UWTROC / WRECKS 图层(WATLEV/CATWRK/VALSOU 映射)

输出: data/hazard_coverage.json 之外的 data/hazards_import.json
      —— build_features 自动加载并入 aids, 与公开数据同一套去重/清点。

用法:
  python pipeline/import_hazards.py                     # 用默认 data/hazards.csv
  python pipeline/import_hazards.py --src 我的礁石.csv
  python pipeline/import_hazards.py --src 图幅.000       # ENC
  python pipeline/import_hazards.py --src 礁石.geojson
  python pipeline/import_hazards.py --template            # 生成 CSV 模板
  python pipeline/import_hazards.py --allow-outside       # 允许图幅外的点
"""
from __future__ import print_function

import argparse
import csv
import io
import json
import os
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import config  # noqa: E402
import hazards as H  # noqa: E402

DEFAULT_SRC = os.path.join(config.DATA_DIR, "hazards.csv")
OUT = os.path.join(config.DATA_DIR, "hazards_import.json")

# 中文/英文/常见别名 -> 内部类型
TYPE_ALIAS = {
    "明礁": "rock_exposed", "明礁(屿)": "rock_exposed", "礁石": "rock_exposed",
    "rock_exposed": "rock_exposed", "rock": "rock_covered",
    "干出礁": "rock_drying", "干出": "rock_drying",
    "rock_drying": "rock_drying", "drying_rock": "rock_drying",
    "适淹礁": "rock_awash", "适淹": "rock_awash",
    "rock_awash": "rock_awash", "awash": "rock_awash",
    "暗礁": "rock_covered", "水下礁": "rock_covered",
    "rock_covered": "rock_covered", "covered_rock": "rock_covered",
    "危险沉船": "wreck_dangerous", "沉船": "wreck_dangerous",
    "wreck": "wreck_dangerous", "wreck_dangerous": "wreck_dangerous",
    "已知深度沉船": "wreck_known_depth", "wreck_known_depth": "wreck_known_depth",
    "桅杆露出沉船": "wreck_superstructure", "部分露出沉船": "wreck_superstructure",
    "wreck_superstructure": "wreck_superstructure",
    # 障碍物(性质不明): 按危险沉船保守表示
    "障碍物": "wreck_dangerous", "不明障碍物": "wreck_dangerous",
    "obstruction": "wreck_dangerous",
    # S-57 WATLEV / CATWRK 取值(ENC 直读时传入)
    "above_water": "rock_exposed", "awash": "rock_awash",
    "covers": "rock_covered", "underwater": "rock_covered",
    "dry": "rock_drying", "non_dangerous": "wreck_known_depth",
    "distributed_remains": "wreck_dangerous",
    "masts_showing": "wreck_superstructure", "hull_showing": "wreck_superstructure",
}
TYPE_CN = H.TYPE_CN

# CSV/属性表列名别名(中英文都收, 大小写不敏感)
FIELD_ALIAS = {
    "name": ("名称", "name", "NAME", "seamark:name", "objectname", "objname"),
    "type": ("类型", "type", "TYPE", "类别", "category", "objclass"),
    "lon": ("经度", "lon", "lng", "longitude", "x"),
    "lat": ("纬度", "lat", "latitude", "y"),
    "dry": ("干出高度", "drying_height", "height", "dry", "干出"),
    "depth": ("深度", "depth", "水深", "valsou", "VALSOU"),
    "note": ("备注", "note", "remark", "说明", "source"),
}

# S-57 ENC 图层 -> GB 类型
S57_LAYERS = {
    "UWTROC": "rock",        # 水下/干出/适淹礁(按 WATLEV 细分)
    "WRECKS": "wreck",       # 沉船(按 CATWRK/VALSOU 细分)
}
# S-57 WATLEV(水位影响) -> seamark:rock:water_level 语义
S57_WATLEV = {1: "above_water", 2: "awash", 3: "covers", 4: "dry",
              5: "dry", 6: "dry", 7: "above_water", 8: "awash", 9: "covers"}
S57_CATWRK = {1: "non_dangerous", 2: "dangerous", 3: "distributed_remains",
              4: "masts_showing", 5: "hull_showing"}


def _f(v):
    if v is None:
        return None
    s = str(v).strip().replace("，", "").replace(" ", "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _pick(props, key):
    for k in FIELD_ALIAS[key]:
        for pk in props:
            if pk.lower() == k.lower():
                v = props[pk]
                if v not in (None, ""):
                    return v
    return None


def _norm_type(raw, name=""):
    """类型归一; 类型缺省时按名称推断(礁/石 -> 暗礁, 沉船 -> 危险沉船)。"""
    s = (str(raw).strip() if raw not in (None, "") else "")
    if s:
        t = TYPE_ALIAS.get(s) or TYPE_ALIAS.get(s.lower())
        if t:
            return t
    if name:
        if any(k in name for k in H.NAME_WRECK_RE):
            return "wreck_dangerous"
        if any(k in name for k in H.NAME_ROCK_RE):
            return "rock_covered"
    return None


# ---------------------------------------------------------------- CSV
def read_rows(path):
    """读 CSV; 跳过空行/注释行/表头行。"""
    rows = []
    with io.open(path, encoding="utf-8-sig") as f:
        for lineno, raw in enumerate(f, 1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            parts = next(csv.reader([line]))
            if len(parts) < 4:
                print(f"  跳过第 {lineno} 行(列数不足): {line[:40]}")
                continue
            if parts[0].strip() in ("名称", "name", "NAME"):
                continue                       # 表头
            rows.append((lineno, [p.strip() for p in parts]))
    return rows


def _rec_from_csv(lineno, parts):
    lon = _f(parts[2]) if len(parts) > 2 else None
    lat = _f(parts[3]) if len(parts) > 3 else None
    dry_h = _f(parts[4]) if len(parts) > 4 else None
    return {
        "ref": f"第 {lineno} 行",
        "name": parts[0] or "",
        "raw_type": parts[1] if len(parts) > 1 else "",
        "lon": lon, "lat": lat,
        "dry": dry_h, "depth": None,
        "note": parts[5] if len(parts) > 5 else "",
    }


# ---------------------------------------------------------------- GeoJSON
def read_geojson(path):
    with io.open(path, encoding="utf-8-sig") as f:
        doc = json.load(f)
    feats = doc.get("features") if isinstance(doc, dict) else None
    if feats is None and isinstance(doc, list):
        feats = doc
    out = []
    for i, f in enumerate(feats or [], 1):
        props = f.get("properties") or {}
        geom = f.get("geometry") or {}
        lon = lat = None
        if geom.get("type") == "Point":
            c = geom.get("coordinates") or []
            if len(c) >= 2:
                lon, lat = c[0], c[1]
        if lon is None:
            lon, lat = _pick(props, "lon"), _pick(props, "lat")
        if lon is None:
            lon, lat = _centroid(geom)
        out.append({
            "ref": f"要素 {i}",
            "name": _pick(props, "name") or "",
            "raw_type": _pick(props, "type") or "",
            "lon": _f(lon), "lat": _f(lat),
            "dry": _f(_pick(props, "dry")),
            "depth": _f(_pick(props, "depth")),
            "note": _pick(props, "note") or "",
        })
    return out


def _centroid(geom):
    """任意几何取中心(环/线取坐标均值, 不做面积重心, 足够定位)。"""
    pts = []

    def walk(g):
        if not isinstance(g, (list, tuple)) or not g:
            return
        if isinstance(g[0], (int, float)) and len(g) >= 2:
            pts.append((g[0], g[1]))
            return
        for x in g:
            walk(x)
    walk(geom.get("coordinates") if isinstance(geom, dict) else None)
    if not pts:
        return None, None
    return (sum(p[0] for p in pts) / len(pts),
            sum(p[1] for p in pts) / len(pts))


# ---------------------------------------------------------------- 矢量文件
def read_vector(path):
    """fiona 读 shp/kml/gpx/gpkg/ENC; 无 fiona 时给出明确指引。"""
    try:
        import fiona
    except Exception as e:                           # noqa: BLE001
        raise RuntimeError("读取 %s 需要 fiona(GDAL): pip install fiona (%s)"
                           % (os.path.splitext(path)[1], e))
    ext = os.path.splitext(path)[1].lower()
    if ext in (".000", ".enc"):
        return read_enc(path)

    out = []
    with fiona.open(path, encoding="utf-8") as src:
        for i, f in enumerate(src, 1):
            props = dict(f.get("properties") or {})
            geom = f.get("geometry")
            g = (dict(geom) if geom else None) or {}
            lon, lat = _centroid(g)
            out.append({
                "ref": f"要素 {i}",
                "name": _pick(props, "name") or "",
                "raw_type": _pick(props, "type") or "",
                "lon": _f(lon), "lat": _f(lat),
                "dry": _f(_pick(props, "dry")),
                "depth": _f(_pick(props, "depth")),
                "note": _pick(props, "note") or "",
            })
    return out


def read_enc(path):
    """S-57 ENC: 读 UWTROC(礁) 与 WRECKS(沉船) 图层。"""
    import fiona
    out = []
    try:
        layers = list(fiona.listlayers(path))
    except Exception as e:                           # noqa: BLE001
        raise RuntimeError("打开 ENC 失败(%s); 需 GDAL 带 S57 驱动" % e)
    for layer in layers:
        base = layer.upper().split(".")[0]
        if base not in S57_LAYERS:
            continue
        kind = S57_LAYERS[base]
        with fiona.open(path, layer=layer, encoding="utf-8") as src:
            for i, f in enumerate(src, 1):
                props = {(k or "").upper(): v for k, v in
                         (f.get("properties") or {}).items()}
                _g = f.get("geometry")
                lon, lat = _centroid(dict(_g) if _g else {})
                lev = props.get("WATLEV")
                cat = props.get("CATWRK")
                try:
                    lev = int(lev)
                except (TypeError, ValueError):
                    lev = None
                try:
                    cat = int(cat)
                except (TypeError, ValueError):
                    cat = None
                raw = kind
                if kind == "rock" and lev in S57_WATLEV:
                    raw = S57_WATLEV[lev]
                if kind == "wreck" and cat in S57_CATWRK:
                    raw = S57_CATWRK[cat]
                out.append({
                    "ref": f"{base} #{i}",
                    "name": str(props.get("OBJNAM") or "").strip(),
                    "raw_type": raw,
                    "lon": _f(lon), "lat": _f(lat),
                    "dry": _f(props.get("HEIGHT")),
                    "depth": _f(props.get("VALSOU")),
                    "note": "S-57 ENC 提取",
                })
    if not out:
        print("  ! ENC 中未找到 UWTROC/WRECKS 要素, 请确认文件与图层名")
    return out


# ---------------------------------------------------------------- 统一构建
def read_any(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in (".csv", ".txt", ""):
        return [_rec_from_csv(ln, parts) for ln, parts in read_rows(path)]
    if ext in (".json", ".geojson"):
        return read_geojson(path)
    return read_vector(path)


def build_features(path, allow_outside=False):
    b = config.BBOX
    recs = read_any(path)
    feats, skipped, seen = [], [], []
    for r in recs:
        name = r["name"] or "无名碍航物"
        typ = _norm_type(r["raw_type"], name)
        lon, lat = r["lon"], r["lat"]
        dry_h, depth = r["dry"], r["depth"]

        if not typ:
            skipped.append((r["ref"], f"类型无法识别: {r['raw_type']!r}"))
            continue
        if lon is None or lat is None:
            skipped.append((r["ref"], "经纬度缺失或不是数字"))
            continue
        inside = (b["lon_min"] <= lon <= b["lon_max"]
                  and b["lat_min"] <= lat <= b["lat_max"])
        if not inside and not allow_outside:
            skipped.append((r["ref"], f"落在图幅外({lon},{lat})"))
            continue
        if typ == "rock_drying" and dry_h is None:
            skipped.append((r["ref"], "干出礁缺干出高度(GB 12319 要求注记)"))
            continue
        if typ == "wreck_known_depth" and depth is None:
            depth = dry_h                     # CSV 允许把该列复用为深度
        if typ == "wreck_known_depth" and depth is None:
            skipped.append((r["ref"], "已知深度沉船缺深度(请填「深度」列)"))
            continue
        # 同一文件里重复录入(坐标几乎相同)只留一条
        dup = next((x for x in seen
                    if abs(x[0] - lon) < 3e-5 and abs(x[1] - lat) < 3e-5), None)
        if dup is not None:
            skipped.append((r["ref"], "与本文件前一条坐标重复(%.5f,%.5f)"
                            % (lon, lat)))
            continue
        seen.append((lon, lat))

        attrs = {"name": name, "note": r["note"] or "人工录入, 须实测核实"}
        if dry_h is not None:
            attrs["drying_height"] = dry_h
        if depth is not None:
            attrs["depth"] = depth
        if typ in H.LINE_TYPES:
            attrs["dangerous"] = True
        feats.append({
            "id": f"imp-{len(feats) + 1}",
            "type": typ,
            "source": "人工录入/外部资料",
            "geom": {"kind": "point", "coords": [round(lon, 6), round(lat, 6)]},
            "attrs": attrs,
        })
    return feats, skipped


# ---------------------------------------------------------------- CSV 模板
TEMPLATE = """# 碍航物录入表 —— GB 12319 明礁/干出礁/适淹礁/暗礁/沉船
# 类型可写中文或内部名: {types}
# 经度/纬度: WGS84 十进制度(至少 5 位小数); 干出高度/深度: 米, 正值
# 以 # 开头的行是注释, 不会被导入
名称,类型,经度,纬度,干出高度,备注
三礁(示例),暗礁,122.7960,30.7180,,实测 2026-11
北礁(示例),明礁,122.8100,30.7320,,
小干出礁(示例),干出礁,122.8000,30.7100,1.8,
无名沉船(示例),危险沉船,122.8050,30.7240,,
""".format(types=" / ".join(sorted(TYPE_ALIAS)))


def main():
    ap = argparse.ArgumentParser(description="导入礁石/沉船等碍航物要素")
    ap.add_argument("--src", default=DEFAULT_SRC,
                    help="csv/geojson/shp/kml/ENC(.000); 默认 data/hazards.csv")
    ap.add_argument("--out", default=OUT, help="输出 JSON")
    ap.add_argument("--allow-outside", action="store_true",
                    help="允许图幅外的点(默认剔除)")
    ap.add_argument("--template", action="store_true",
                    help="生成 CSV 模板到 --src 后退出")
    ap.add_argument("--list-types", action="store_true",
                    help="列出可用的类型写法后退出")
    args = ap.parse_args()

    if args.list_types:
        for k in sorted(set(TYPE_ALIAS.values())):
            cn = "、".join(sorted(a for a, v in TYPE_ALIAS.items() if v == k))
            print(f"  {k:<22} {cn}")
        return
    if args.template:
        with io.open(args.src, "w", encoding="utf-8") as f:
            f.write(TEMPLATE)
        print(f"[hazard] 模板已写入 {args.src}")
        return

    if not os.path.exists(args.src):
        print(f"[hazard] 未找到 {args.src}, 跳过(图上将只靠公开数据/岸线礁屿/示意)")
        _write(args.out, [], 0, args.src)
        return

    feats, skipped = build_features(args.src, args.allow_outside)
    _write(args.out, feats, len(skipped), args.src)

    print(f"[hazard] 导入 {len(feats)} 个碍航物 -> {args.out}")
    from collections import Counter
    cnt = Counter(TYPE_CN.get(f["type"], f["type"]) for f in feats)
    if cnt:
        print("  " + " / ".join(f"{k} {v}" for k, v in cnt.items()))
    for ref, why in skipped:
        print(f"  ! 跳过{ref}: {why}")
    if feats:
        print("  下一步: python pipeline/run_all.py  (符号/危险线/干出高度自动配齐)")


def _write(path, feats, n_skip, src):
    out = {
        "source": "人工录入/外部资料",
        "src_file": os.path.basename(src),
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "count": len(feats),
        "skipped": n_skip,
        "features": feats,
    }
    with io.open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)


def load(path=OUT):
    """给 build_features 用: 读导入结果, 无文件则返回空。"""
    if not os.path.exists(path):
        return []
    try:
        with io.open(path, encoding="utf-8") as f:
            return json.load(f).get("features", [])
    except Exception:                        # noqa: BLE001
        return []


if __name__ == "__main__":
    main()
