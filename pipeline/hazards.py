# -*- coding: utf-8 -*-
"""碍航物(明礁/干出礁/适淹礁/暗礁/沉船)获取 — 统一入口与覆盖清点
====================================================================
痛点(2026-12 嵊山—枸杞图幅暴露): 图上"0 礁 0 沉船"不是渲染 bug, 而是
获取链断裂 —— 四个断点全都要堵:

  1. 标签覆盖窄: 只查 seamark:type=rock/wreck, 漏掉 obstruction、
     natural=rock|reef|shoal|bare_rock|stone、man_made=wreck、historic=wreck;
  2. 查询太重: 一条 overpass 查全部 seamark:* 容易被网关超时, 超时即全空;
  3. 名称线索未用: OSM 里"礁"字地名、岸线小礁屿都是现成证据, 却被当普通陆地;
  4. 无覆盖清点: 哪类要素缺、缺了用不用示意、示意占多少, 图面和报告都看不出来。

本模块只负责"取到/归并/清点/披露", 不画图(布点几何在 build_features)。
四类通道按可靠性排序, 高者覆盖低者:

  4 import     人工/外部资料(实测、《改正通告》、ENC 摘录)  ← 最可靠
  3 public     公开矢量(OSM/OpenSeaMap 各类标签 + 名称线索)
  2 coastline  岸线几何(OSM 岸线中的小礁屿 -> 明礁, 位置真实)
  1 schematic  位置示意(仅当某类**完全没有**数据时补, 强制披露)

任何一类都补不上时, 不静默通过: G11 判 FAIL, G21 披露通道成败。
"""
from __future__ import print_function

import json
import os
import time

import config

# ---------------------------------------------------------------- 类型表
# 顺序即图例顺序, 也是"覆盖清点"的固定口径: 7 类缺一不可。
TYPES = ("rock_exposed", "rock_drying", "rock_awash", "rock_covered",
         "wreck_dangerous", "wreck_known_depth", "wreck_superstructure")
TYPE_CN = {
    "rock_exposed": "明礁", "rock_drying": "干出礁", "rock_awash": "适淹礁",
    "rock_covered": "暗礁", "wreck_dangerous": "危险沉船",
    "wreck_known_depth": "已知深度沉船", "wreck_superstructure": "桅杆露出沉船",
}
# 需加危险线(点线圈)的类型: GB 12319 对不依比例的危险礁石/沉船
LINE_TYPES = frozenset(("rock_drying", "rock_awash", "rock_covered",
                        "wreck_dangerous", "wreck_known_depth"))
# 注记必备的数值: 缺了就是图式缺项(干出礁必须注干出高度)
REQUIRED_ATTR = {"rock_drying": ("drying_height",),
                 "wreck_known_depth": ("depth",),
                 "wreck_superstructure": ("drying", "drying_height")}

RANK = {"import": 4, "public": 3, "coastline": 2, "schematic": 1}
RANK_CN = {"import": "人工/外部资料", "public": "公开矢量数据",
           "coastline": "岸线礁屿几何", "schematic": "位置示意(非实测)"}

# 名称线索: 只认与碍航物强相关的中文词。单字"石/排"太常见(石塘/石化/石排镇),
# 不作为线索 —— 宁可漏一个地名, 不可把村庄画成礁石。
NAME_ROCK_RE = ("礁", "岩礁", "礁石")
NAME_WRECK_RE = ("沉船", "沉舟", "沉没", "残骸", "wreck", "Wreck")
# 名称线索的黑名单标签: 出现在陆上设施/道路/建筑上的, 一律不认
LANDISH_TAGS = ("highway", "building", "place", "amenity", "landuse",
                "railway", "shop", "tourism", "office", "boundary")
# 名称黑名单: 含"礁"字的民用设施名(客栈/大桥/码头/公司…), 绝不能画成礁石。
# 实测踩过: "嵊泗泊心枕海客栈(三礁江大桥分店)"、"三礁江大桥" 都被名称线索命中。
NAME_BLACKLIST = ("客栈", "酒店", "宾馆", "旅馆", "民宿", "饭店", "餐厅",
                  "公司", "有限", "工厂", "车间", "小区", "公寓", "超市",
                  "商店", "市场", "学校", "医院", "车站", "码头", "大桥",
                  "隧道", "公路", "铁路", "景区", "公园", "广场", "停车场",
                  "加油站", "变电", "泵站", "闸", "管理房", "村委会")


def source_kind(feat):
    """要素来源归类(与 confidence.grade 同一套口径, 但更细分)。

    注意判定顺序: "示意/演示"必须先判。示意图示的来源文案是
    "演示要素(位置示意, 非实测)", 里面含"实测"二字; 若先判"实测",
    示意要素会被误记成人工实测数据 —— 这正是最不能出错的地方。
    """
    s = (feat.get("source") or "").lower()
    if "示意" in s or "演示" in s or "schematic" in s:
        return "schematic"
    if "岸线" in s:
        return "coastline"
    if "人工" in s or "外部资料" in s or "实测" in s:
        return "import"
    return "public"


# ---------------------------------------------------------------- 标签分类
def classify_rock(tags):
    """seamark:rock:* -> GB 12319 四类礁石。"""
    lvl = (tags.get("seamark:rock:water_level") or "").lower()
    dry_h = tags.get("seamark:rock:drying_height")
    if lvl in ("awash", "flush"):
        return "rock_awash"
    if lvl in ("dry", "always_dry", "drying"):
        return "rock_drying"
    if lvl in ("above_water", "permanent", "always_above"):
        return "rock_exposed"
    if lvl in ("covers", "underwater", "always_underwater"):
        return "rock_covered"
    if dry_h:
        return "rock_drying"
    # 只有"礁"、没有水位也没有干出高度: 按暗礁保守表示。
    # 宁可高估危险, 不可当明礁冒险 —— 与 GB 12327 的保守原则一致。
    return "rock_covered"


def classify_wreck(tags):
    cat = (tags.get("seamark:wreck:category") or "").lower()
    depth = tags.get("seamark:wreck:depth")
    if cat in ("hull_showing", "superstructure", "masts_showing"):
        return "wreck_superstructure"
    if depth:
        return "wreck_known_depth"
    return "wreck_dangerous"


def classify_obstruction(tags):
    """障碍物: 性质明确的按性质归类, 不明的按沉船保守表示。"""
    cat = (tags.get("seamark:obstruction:category") or "").lower()
    if cat in ("rock", "boulder", "rock_covered", "rock_awash"):
        return "rock_awash" if "awash" in cat else "rock_covered"
    if cat in ("wreck", "hull"):
        return "wreck_dangerous"
    return "wreck_dangerous"


def hazard_type(tags, on_water=True):
    """从 OSM 标签判定 GB 碍航物类型; 不是碍航物返回 None。

    on_water: 点位是否落在水域。名称线索只在水中才认(岸上的"礁石路"不是礁)。
    """
    stype = tags.get("seamark:type")
    if stype == "rock":
        return classify_rock(tags)
    if stype == "wreck":
        return classify_wreck(tags)
    if stype == "obstruction":
        return classify_obstruction(tags)

    nat = tags.get("natural")
    if nat == "reef":
        return "rock_covered"        # 水下礁(reef 语义即没入水中)
    if nat == "rock":
        # 光秃岩: 在水里即出水明礁; 在岸上是山体裸岩, 不是碍航物
        return "rock_exposed" if on_water else None
    if nat == "bare_rock":
        return "rock_exposed" if on_water else None
    if tags.get("man_made") == "wreck" or tags.get("historic") == "wreck":
        return "wreck_dangerous"

    # 名称线索(最后一道, 只在水域生效)
    name = tags.get("name") or tags.get("seamark:name") or ""
    if any(k in name for k in NAME_BLACKLIST):
        return None                      # 客栈/大桥/码头…: 含"礁"字但不是礁
    # place=island/islet 且名字带"礁": OSM 把它登记成岛屿, 说明出水(明礁)。
    # 实测这一条捞回了嵊山—枸杞图幅的岩牛礁/水底笋礁/桶礁等一批真礁名。
    if tags.get("place") in ("island", "islet") and name:
        if not any(k in name for k in NAME_ROCK_RE):
            return None
        # 名字自称"水底/水下/暗礁"的, 即便被登记为 island 也按暗礁(保守)
        if any(k in name for k in ("水底", "水下", "暗礁", "隐礁", "沉")):
            return "rock_covered"
        return "rock_exposed"
    if not on_water:
        return None
    if any(k in tags for k in LANDISH_TAGS) or tags.get("natural") == "coastline":
        return None
    if not name:
        return None
    if any(k in name for k in NAME_WRECK_RE):
        return "wreck_dangerous"
    if any(k in name for k in NAME_ROCK_RE):
        return "rock_covered"
    return None


def is_hazard_tags(tags):
    """给 map_seamarks 用: 这条 OSM 要素是否属于碍航物(避免两边重复计数)。"""
    return (tags.get("seamark:type") in ("rock", "wreck", "obstruction")
            or tags.get("natural") in ("rock", "reef", "bare_rock")
            or tags.get("man_made") == "wreck"
            or tags.get("historic") == "wreck")


# ---------------------------------------------------------------- 几何工具
def _coord(e):
    """OSM 要素坐标: node 用 lat/lon, way/relation 用 center 或顶点均值。"""
    if e.get("type") == "node" and "lon" in e and "lat" in e:
        return [float(e["lon"]), float(e["lat"])]
    c = e.get("center")
    if isinstance(c, dict) and "lon" in c and "lat" in c:
        return [float(c["lon"]), float(c["lat"])]
    gl = e.get("geometry") or []
    gl = [g for g in gl if g]
    if gl:
        return [sum(g["lon"] for g in gl) / len(gl),
                sum(g["lat"] for g in gl) / len(gl)]
    return None


def _land_index(ring_info):
    """构造落陆判定(岸线环 -> shapely 多边形集合)。无 shapely 时返回 None。"""
    if not ring_info:
        return None
    try:
        from shapely.geometry import Polygon
        from shapely.ops import unary_union
    except Exception:                                # noqa: BLE001
        return None
    polys = [Polygon(r["ring"]) for r in ring_info
             if r.get("kind") == "land" and len(r["ring"]) >= 4]
    polys = [p for p in polys if not p.is_empty]
    if not polys:
        return None
    return {"union": unary_union(polys),
            # >1e-5 deg²(约 10 万 m², 300m 见方)算"大块陆地"; 小于它的多为礁屿
            "big": [p for p in polys if p.area > 1e-5]}


def _in_bbox(c):
    b = config.BBOX
    return (b["lon_min"] <= c[0] <= b["lon_max"]
            and b["lat_min"] <= c[1] <= b["lat_max"])


# ---------------------------------------------------------------- 公开数据映射
def map_public(elements, ring_info=None):
    """OSM 要素 -> GB 碍航物要素。返回 (features, unsupported)。

    unsupported 记录"看到了但本图式集不表示"的要素(如 natural=shoal 浅滩:
    属等深线/浅滩面表达, 不画礁石符号), 以便在覆盖报告里如实交代,
    而不是悄悄丢掉。
    """
    land = _land_index(ring_info)
    out, still = [], []
    seen = set()
    for e in elements or []:
        t = e.get("tags") or {}
        coord = _coord(e)
        if coord is None or not _in_bbox(coord):
            continue
        key = (e.get("type"), e.get("id"))
        if key in seen:
            continue
        seen.add(key)

        on_water = True
        on_big_land = False
        if land is not None:
            try:
                from shapely.geometry import Point
                pt = Point(coord)
                on_water = not land["union"].contains(pt)
                on_big_land = (not on_water
                               and any(p.contains(pt) for p in land["big"]))
            except Exception:                        # noqa: BLE001
                on_water = True
        # 有明确 seamark 标签的礁石/沉船即便落在"陆地"(礁岩本身被识别成陆地环)
        # 也照收, 只标记待核对; 名称线索则必须在水里。
        typ = hazard_type(t, on_water=on_water)
        if typ is None:
            if t.get("natural") in ("shoal", "shingle", "scree"):
                still.append({"osm": "%s/%s" % (e.get("type"), e.get("id")),
                              "name": t.get("name", ""),
                              "tags": {k: v for k, v in t.items() if k != "name"},
                              "reason": "浅滩/砾石类, 由等深线与浅滩范围表达, "
                                        "不出礁石符号"})
            continue
        if not on_water and typ != "rock_exposed" and "seamark:type" not in t:
            continue                                 # 岸上的名称线索不可信

        name = t.get("seamark:name") or t.get("name") or ""
        attrs = {"name": name or TYPE_CN[typ]}
        lvl = (t.get("seamark:rock:water_level") or "").lower()
        dry_h = t.get("seamark:rock:drying_height")
        depth = t.get("seamark:wreck:depth")
        # 由名称推断的要素: 必须带推断标记, 免得被当成实测
        if t.get("place") in ("island", "islet") and not t.get("seamark:type"):
            attrs["note"] = ("OSM 岛屿/礁石标注(出水礁), 高程未测, "
                             "位置与范围须实测核实")
            attrs["inferred"] = True
        elif not t.get("seamark:type") and not (t.get("natural") or
                                               t.get("man_made") or t.get("historic")):
            attrs["note"] = "OSM 名称线索推断(名称含碍航物字样), 位置与性质须实测核实"
            attrs["inferred"] = True
        elif typ in ("rock_covered", "rock_awash") and not lvl:
            attrs["note"] = "OSM 公开数据, 水位未注明(按保守表示), 须实测核实"
        else:
            attrs["note"] = "OSM 公开数据, 须实测核实"
        if lvl:
            attrs["water_level"] = lvl
        if dry_h:
            try:
                attrs["drying_height"] = round(float(dry_h), 1)
            except (TypeError, ValueError):
                pass
        if depth:
            try:
                attrs["depth"] = round(float(depth), 1)
            except (TypeError, ValueError):
                pass
        if typ in LINE_TYPES:
            attrs["dangerous"] = True
        if not on_water:
            attrs["on_land"] = True                  # 交 G11 人工核对
        if on_big_land and typ == "rock_exposed":
            # 名字带礁、位置却落在主岛岸线里: 多为岸线附属礁/岬角, 保留但标注
            attrs["onshore_rock"] = True

        out.append({
            "id": "osm-%s-%s" % (e.get("type"), e.get("id", len(out))),
            "type": typ,
            "source": "OpenSeaMap/OSM 公开数据",
            "geom": {"kind": "point", "coords": [round(coord[0], 6),
                                                 round(coord[1], 6)]},
            "attrs": attrs,
        })
    return out, still


# ---------------------------------------------------------------- 去重归并
def _dist_m(a, b):
    dlon = (a[0] - b[0]) * 111319.49 * 0.87      # 取中纬度近似
    dlat = (b[1] - a[1]) * 111319.49
    return (dlon ** 2 + dlat ** 2) ** 0.5


def dedupe(feats, radius_m=40.0, log=None):
    """同一处碍航物被多个通道收录时只留最可靠的一条。

    典型: 手工导入的实测礁石与 OSM 上同名礁位相差几十米;
    同一礁石又同时出现在 seamark=rock 与 natural=rock 两条查询里。
    规则: 先按来源可靠性, 再按"属性更完整"(有干出高度/深度者优先)。
    """
    ordered = sorted(
        feats,
        key=lambda f: (-RANK.get(source_kind(f), 0),
                       -len([v for v in f.get("attrs", {}).values() if v])))
    kept, dropped = [], 0
    for f in ordered:
        c = f["geom"].get("coords")
        if not c:
            continue
        kind = source_kind(f)
        dup = next((k for k in kept
                    if k["geom"]["kind"] == "point"
                    and _same_family(k["type"], f["type"])
                    and _dist_m(c, k["geom"]["coords"])
                    < (radius_m if source_kind(k) != kind else radius_m * 0.3)),
                   None)
        if dup is not None:
            # 保留者属性缺项、被丢弃者有值: 补齐(如干出高度)
            for k, v in f.get("attrs", {}).items():
                if v not in (None, "", 0) and not dup["attrs"].get(k):
                    dup["attrs"][k] = v
            dropped += 1
            continue
        kept.append(f)
    if dropped and log:
        log.append("去重合并 %d 处(同一碍航物被多通道收录)" % dropped)
    return kept, dropped


def _same_family(a, b):
    return a.split("_")[0] == b.split("_")[0]       # rock_* 与 wreck_*


def thin_symbols(feats, gap_m=60.0, log=None):
    """礁群符号避让: 同类同通道的碍航物若近于 gap_m, 只留一个代表。

    1:25000 图上 1mm = 25m, 不依比例礁石符号半径约 1mm(25m)。两处相距 45m
    的礁石各画一个符号, 图面就是两个符号压在一起、两条危险线套在一起
    —— 读者会以为是一处, 反而不如按 GB 12319 的礁群惯例合并表示。
    保留优先级: 有名字 > 属性更全 > 先到。
    """
    ordered = sorted(feats, key=lambda f: (0 if (f.get("attrs") or {}).get("name")
                                          else 1, -len(f.get("attrs") or {})))
    kept, dropped = [], 0
    for f in ordered:
        c = f["geom"].get("coords")
        if not c:
            continue
        near = next((k for k in kept
                     if k["type"] == f["type"]
                     and source_kind(k) == source_kind(f)
                     and _dist_m(c, k["geom"]["coords"]) < gap_m), None)
        if near is not None:
            dropped += 1
            continue
        kept.append(f)
    if dropped and log:
        log.append("礁群符号避让 %d 处(同类相距 <%.0fm, 按礁群惯例合并表示)"
                   % (dropped, gap_m))
    return kept, dropped


# ---------------------------------------------------------------- 覆盖清点
def coverage(feats):
    """按 7 类清点: 每类多少个、多少真实、多少示意、来自哪些通道。"""
    types = {t: {"count": 0, "real": 0, "schematic": 0, "sources": {}}
             for t in TYPES}
    by_source = {k: 0 for k in RANK}
    unknown = []
    for f in feats:
        t = f.get("type")
        if t not in types:
            unknown.append(t)
            continue
        kind = source_kind(f)
        rec = types[t]
        rec["count"] += 1
        rec["sources"][kind] = rec["sources"].get(kind, 0) + 1
        if kind == "schematic":
            rec["schematic"] += 1
        else:
            rec["real"] += 1
        by_source[kind] = by_source.get(kind, 0) + 1
    total = sum(v["count"] for v in types.values())
    sch = by_source.get("schematic", 0)
    missing = [t for t in TYPES if types[t]["count"] == 0]
    return {
        "total": total,
        "types": types,
        "by_source": by_source,
        "schematic_share": round(sch / total, 3) if total else 0.0,
        "missing": missing,
        "unknown_types": unknown,
        "usable_for_navigation": False,
    }


def summary_text(cov):
    """控制台一行清点, 例: 碍航物 37 处 | 明礁 13 / 干出礁 2 / ... | 示意 30%"""
    parts = ["%s %d" % (TYPE_CN[t], cov["types"][t]["count"]) for t in TYPES]
    src = "、".join("%s %d" % (RANK_CN[k], cov["by_source"][k])
                   for k in ("import", "public", "coastline", "schematic")
                   if cov["by_source"].get(k))
    return ("碍航物 %d 处 | %s | 来源: %s | 示意占比 %.0f%%"
            % (cov["total"], " / ".join(parts), src or "无",
               cov["schematic_share"] * 100))


def disclosure_text(cov, acquisition=None):
    """图廓/报告用的披露文本: 把"哪类是真的、哪类是示意"写清楚。"""
    sch_types = [t for t in TYPES if cov["types"][t]["schematic"]]
    src = cov["by_source"]
    if not cov["total"]:
        return ("本图幅未取得任何礁石/沉船数据(公开数据源无覆盖, 亦无人工导入); "
                "GB 12319 要求的明礁/干出礁/适淹礁/暗礁/沉船未表示, "
                "本图不得用于判断航道安全")
    txt = "碍航物共 %d 处: " % cov["total"]
    real_bits = []
    if src.get("import"):
        real_bits.append("人工/外部资料 %d" % src["import"])
    if src.get("public"):
        real_bits.append("公开矢量数据 %d" % src["public"])
    if src.get("coastline"):
        real_bits.append("岸线礁屿几何 %d" % src["coastline"])
    if real_bits:
        txt += "位置有据 %d 处(%s); " % (sum(src.get(k, 0) for k in
                                          ("import", "public", "coastline")),
                                     "、".join(real_bits))
    if sch_types:
        txt += ("位置示意 %d 处(%s): 该类型本图幅无实测数据, 按本图幅岸线几何"
                "推断布设, 非实测位置; "
                % (sum(cov["types"][t]["schematic"] for t in sch_types),
                   "、".join(TYPE_CN[t] for t in sch_types)))
    if acquisition:
        ok = sum(1 for q in acquisition if q.get("ok"))
        txt += "公开数据查询 %d/%d 成功; " % (ok, len(acquisition))
    return txt + "正式航海图须用海道测量成果/《改正通告》/ENC 复核。"


def report(cov, unsupported=None, acquisition=None, path=None, extra=None):
    """写 data/hazard_coverage.json —— 机器可读的获取台账。"""
    doc = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "bbox": config.BBOX,
        "coverage": cov,
        "acquisition": acquisition or [],
        "unsupported": unsupported or [],
        "disclosure": disclosure_text(cov, acquisition),
        "legend_note": ("示意要素仅为图式演示, 不得据此航行"
                        if cov["schematic_share"] > 0 else ""),
        "usable_for_navigation": False,
    }
    if extra:
        doc.update(extra)
    if path:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=2)
    return doc


def load_coverage():
    p = os.path.join(config.DATA_DIR, "hazard_coverage.json")
    if not os.path.exists(p):
        return None
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:                                # noqa: BLE001
        return None
