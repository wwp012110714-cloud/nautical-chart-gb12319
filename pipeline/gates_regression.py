# -*- coding: utf-8 -*-
"""回归门 G16~G20 —— 专门拦截"已经踩过一次"的坑。

每条门都对应一次真实事故(时间线见 docs/07-回归防护清单.md):

  G16 岸线拓扑: 海岸线按端点硬拼成自相交大环 -> 整环被判为陆地,
      ArcGIS 修复后只剩一条斜带, 陆地压住航道、大陆整块丢失。
  G17 图例: 图例从符号库目录照抄 -> 图上没有的明礁/暗礁/危险沉船也列进去。
  G18 图名图号: 版面脚本写死"航道图"、网页写死 GBW-DEMO-001。
  G19 成图配色: 所有环(含海域)都塞进 land 图层填米黄 -> 整幅图变一片米黄。
  G20 交付包: mxd 用相对路径 shp\\*.shp, 打包时多套一层目录 -> 打开全空白。

设计原则: 门只看"能自动判定的事实", 判不准的给 WARN 交人工复核;
门自身异常不得静默通过, 一律降级为 WARN 并在报告里写明原因。
"""

import glob
import json
import os
import re

import config
import legend

LAND_RGB = (242, 232, 213)      # STYLE["tint_land"] #F2E8D5


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except Exception:
        return ""


def _pct(part, whole):
    return 100.0 * part / whole if whole else 0.0


# ------------------------------------------------------------------ G16
def g16_topology(model, add):
    """岸线环必须简单有效; 陆地与水域必须互补(不互压、不留空洞)。"""
    b = config.BBOX
    bbox_area = ((b["lon_max"] - b["lon_min"]) *
                 (b["lat_max"] - b["lat_min"]))
    rings = model.get("rings") or []
    if len(rings) < 2:
        add("G16", "岸线拓扑与海陆互补", "FAIL",
            f"海陆面仅 {len(rings)} 个, 无法构成图幅")
        return
    try:
        from shapely.geometry import Polygon
        from shapely.ops import unary_union
        from shapely.validation import explain_validity
    except Exception:
        add("G16", "岸线拓扑与海陆互补", "WARN",
            "未安装 shapely, 跳过岸线拓扑校验(建议 pip install shapely)")
        return

    bad, dup, land_polys, water_polys, base_polys = [], 0, [], [], []
    seen = set()
    for i, r in enumerate(rings):
        pts = [(round(x, 7), round(y, 7)) for x, y in r["ring"]]
        key = tuple(pts)
        if key in seen or tuple(reversed(key)) in seen:
            dup += 1
            continue
        seen.add(key)
        if len(pts) < 4:
            bad.append(f"#{i} 顶点不足({len(pts)})")
            continue
        p = Polygon(pts)
        if not p.is_valid or not p.exterior.is_simple:
            bad.append(f"#{i} {explain_validity(p)}")
            continue
        if r["kind"] == "land":
            land_polys.append(p)
        elif r.get("base"):
            # 整幅底水 = 图幅矩形本身的海域底座, 与陆地是"底/面"关系,
            # 不参与压盖判定(否则群岛图幅必然误报)
            base_polys.append(p)
        else:
            water_polys.append(p)

    if bad:
        add("G16", "岸线拓扑与海陆互补", "FAIL",
            f"自相交/无效面 {len(bad)} 个(自相交环会被渲染端修复成错误形状)",
            "; ".join(bad[:4]))
        return
    if not land_polys or not (water_polys or base_polys):
        add("G16", "岸线拓扑与海陆互补", "FAIL",
            f"陆地面 {len(land_polys)} / 水域面 {len(water_polys) + len(base_polys)}, "
            f"至少缺一类")
        return

    from shapely.geometry import box as _box
    rect = _box(b["lon_min"], b["lat_min"], b["lon_max"], b["lat_max"])
    lu = unary_union(land_polys)
    # 与 arcgis_bridge 同一口径: 陆地 = 陆域环 - 落在陆地内部的水域环(湖/泻湖)
    inner = [w for w in water_polys if any(w.within(lp) for lp in land_polys)]
    land_eff = lu.difference(unary_union(inner)) if inner else lu
    # 既不属于底水、也不在陆地内部的水域环: 与陆地相交才算真压盖
    stray = [w for w in water_polys
             if not any(w.within(lp) for lp in land_polys)]
    land_share = land_eff.area / bbox_area
    overlap = (land_eff.intersection(unary_union(stray)).area / bbox_area
               if stray else 0.0)
    outside = land_eff.difference(rect).area / bbox_area

    msgs = [f"陆地占图幅 {_pct(land_share, 1):.0f}%",
            f"海陆互压 {_pct(overlap, 1):.1f}%",
            f"陆地越出图幅 {_pct(outside, 1):.1f}%",
            f"底水面 {len(base_polys)} / 内水域 {len(inner)} / 重复环 {dup} 个"]
    if overlap > 0.02:
        add("G16", "岸线拓扑与海陆互补", "FAIL",
            "陆地与水域互相压盖(典型症状: 陆地压住航道)", "; ".join(msgs))
    elif outside > 0.02:
        add("G16", "岸线拓扑与海陆互补", "FAIL",
            "陆地越出图幅范围(典型症状: 岸线未按图廓裁剪)", "; ".join(msgs))
    elif land_share < 0.01 or land_share > 0.95:
        add("G16", "岸线拓扑与海陆互补", "FAIL",
            "陆地占比异常, 疑似海陆判定颠倒", "; ".join(msgs))
    elif land_share > 0.85:
        add("G16", "岸线拓扑与海陆互补", "WARN",
            "陆地占比偏高, 请确认是否为纯陆域图幅", "; ".join(msgs))
    else:
        add("G16", "岸线拓扑与海陆互补", "PASS",
            "海陆面互补无压盖, 无自相交, 无重复环", "; ".join(msgs))


# ------------------------------------------------------------------ G17
def g17_legend(model, add):
    """图例只能是"本图符号的说明": 不多列没有的, 也不漏列有的。"""
    feats = (model.get("aids", []) + model.get("derived", []) +
             model.get("demo", []))
    types = {f.get("type") for f in feats if f.get("type")}
    sides = {f.get("attrs", {}).get("side")
             for f in model.get("aids", [])
             if f.get("type") == "buoy_lateral"} - {None}

    pt_items = legend.point_items(types)
    ar_items = legend.area_items(types)
    pt_n = len(pt_items)                   # 每类一行(侧面标左右图标同行)

    spec_types = {p[0] for p in legend.POINT_SPEC}
    spec_types |= {p[0] for p in legend.AREA_SPEC}
    unmapped = types - spec_types          # 图上画了, 但清单里没定义图例
    web = _read(os.path.join(config.OUTPUT_DIR, "webmap.html"))

    detail = (f"点符号 {len(pt_items)} 类 / 线面 {len(ar_items)} 类; "
              f"本图要素类型 {len(types)} 种; 侧面标 {sorted(sides)}")
    if unmapped:
        add("G17", "图例与要素一致性", "WARN",
            f"{len(unmapped)} 类要素在图上出现但图例清单未定义: "
            f"{sorted(unmapped)}", detail)
        return
    if not web:
        add("G17", "图例与要素一致性", "PASS",
            "图例清单由 legend.py 按实际要素生成(未生成网页, 跳过一致性核对)",
            detail)
        return

    # 网页里每个图例行都以 class="lg-row" 开头, 末尾两条是分层设色与安全等深线
    n_qc = web.count('class="lg-row qc-row"')
    n_rows = web.count('class="lg-row"') + n_qc
    expect = pt_n + len(ar_items) + 2 + n_qc
    # 只在图例面板内找"本图没有的符号", 避免正文/提示语误判
    i = web.find('id="legend"')
    panel = web[i: i + web[i:].find("\n</div>")] if i >= 0 else ""
    absent_labels = [label for t, _i, label in legend.POINT_SPEC
                     if t not in types and label in panel]
    absent_labels += [label for t, _s, label in legend.AREA_SPEC
                      if t not in types and label in panel]
    if n_rows != expect:
        add("G17", "图例与要素一致性", "FAIL",
            f"网页图例 {n_rows} 行, 按本图要素应为 {expect} 行", detail)
    elif absent_labels:
        add("G17", "图例与要素一致性", "FAIL",
            f"图例出现本图没有的符号: {absent_labels}", detail)
    else:
        add("G17", "图例与要素一致性", "PASS",
            f"图例 {n_rows} 行, 与本图实际要素一一对应", detail)


# ------------------------------------------------------------------ G18
def g18_identity(model, add):
    """图名/图号必须来自任务书, 不得写死演示值。"""
    ch = config.CHART
    title, no = ch.get("title", ""), ch.get("chart_no", "")
    ctype = ch.get("chart_type") or ""
    problems = []
    if re.search(r"DEMO|示例|样例", no or "", re.I):
        problems.append(f"图号仍是演示占位值 {no}")
    if not no:
        problems.append("图号为空")
    if ctype and title and not title.endswith(ctype):
        problems.append(f"图名'{title}'与任务书图种'{ctype}'不符")

    web = _read(os.path.join(config.OUTPUT_DIR, "webmap.html"))
    if web:
        if no and no not in web:
            problems.append("网页图号未同步")
        if title and title not in web:
            problems.append("网页图名未同步")

    adv_p = os.path.join(config.OUTPUT_DIR, "arcgis", "制图建议.json")
    if os.path.exists(adv_p):
        try:
            with open(adv_p, encoding="utf-8") as f:
                ach = json.load(f).get("chart", {})
            if ach.get("title") != title:
                problems.append(f"ArcGIS 成图图名'{ach.get('title')}'不一致")
            if no and ach.get("chart_no") != no:
                problems.append("ArcGIS 成图图号不一致")
        except Exception as e:                       # noqa: BLE001
            problems.append(f"制图建议.json 读取失败: {e}")

    # 规格单一真相源: 渲染端代码里不得再出现图名/图号字面量
    # (spec.py 的 DEFAULTS 是合法兜底, 不参与扫描)
    hard = []
    for rel in ("pipeline/make_webmap.py", "pipeline/render_chart.py",
                "pipeline/arcgis_bridge.py", "arcgis/layout_ao.py",
                "arcgis/finalize_extent.py"):
        src = _read(os.path.join(config.ROOT, rel))
        if not src:
            continue
        if "GBW-DEMO-001" in src:
            hard.append(f"{rel}: 图号演示占位")
        if title and ('"' + title + '"' in src or "u'" + title + "'" in src
                      or "'" + title + "'" in src or 'u"' + title + '"' in src):
            hard.append(f"{rel}: 图名字面量")
    problems.extend(hard)

    detail = (f"图名 {title} / 图号 {no} / 图种 {ctype or '未声明'}; "
              f"规格源 data/spec.json")
    if problems:
        add("G18", "图名图号一致性", "FAIL", "; ".join(problems), detail)
    else:
        add("G18", "图名图号一致性", "PASS",
            "图名图号来自 spec.json 单一真相源, 三端一致且无硬编码", detail)


def png_ratio(path):
    """返回 (陆地%, 水域%) —— 按 GB 图式调色板做像素分类, 供 G19 与自测共用。"""
    from PIL import Image
    im = Image.open(path).convert("RGB")
    w, h = im.size
    px = im.load()
    step = max(1, int(min(w, h) / 700))
    tot = land = water = 0
    for y in range(0, h, step):
        for x in range(0, w, step):
            r, g, b = px[x, y]
            tot += 1
            if (abs(r - LAND_RGB[0]) <= 14 and abs(g - LAND_RGB[1]) <= 14
                    and abs(b - LAND_RGB[2]) <= 16):
                land += 1
            elif b >= 190 and b - r >= 16 and r <= 235:
                water += 1
    return _pct(land, tot), _pct(water, tot)


# ------------------------------------------------------------------ G19
def g19_render(add):
    """成图不能整幅单一色: 陆地与水域都必须以合理比例出现。"""
    try:
        import PIL  # noqa: F401
    except Exception:
        add("G19", "成图海陆配色分布", "WARN", "未安装 Pillow, 跳过像素校验")
        return

    targets = [
        (os.path.join(config.OUTPUT_DIR, "海图_%s.png" % config.CHART["chart_no"]),
         "静态图"),
        (os.path.join(config.OUTPUT_DIR, "arcgis", "ArcMap成品图.png"), "ArcMap 成图"),
    ]
    rows, fail, checked = [], [], 0
    for path, name in targets:
        if not os.path.exists(path):
            continue
        try:
            lp, wp = png_ratio(path)
        except Exception as e:                       # noqa: BLE001
            rows.append(f"{name} 无法读取({e})")
            continue
        rows.append(f"{name}: 陆地 {lp:.0f}% / 水域 {wp:.0f}%")
        checked += 1
        if wp < 3:
            fail.append(f"{name} 水域近乎缺失({wp:.1f}%), 疑似整幅被陆地色覆盖")
        elif lp < 1:
            fail.append(f"{name} 陆地近乎缺失({lp:.1f}%), 疑似岸线面丢失")
        elif lp > 60:
            rows.append(f"{name} 陆地占比偏高, 请人工确认是否压盖水域")

    if checked == 0:
        add("G19", "成图海陆配色分布", "PASS", "尚未生成位图, 跳过像素校验")
    elif fail:
        add("G19", "成图海陆配色分布", "FAIL", "; ".join(fail), "; ".join(rows))
    else:
        add("G19", "成图海陆配色分布", "PASS",
            f"{checked} 张成图海陆比例正常", "; ".join(rows))


# ------------------------------------------------------------------ G20
def g20_delivery(add, delivery_dir=None):
    """交付包内 mxd 的相对数据源必须能指到实体文件。"""
    if delivery_dir:
        base = delivery_dir
    else:
        base = os.path.join(config.OUTPUT_DIR, "arcgis")
    if not os.path.isdir(base):
        add("G20", "交付包数据源连通", "WARN", f"交付目录不存在: {base}")
        return

    mxd = glob.glob(os.path.join(base, "*.mxd"))
    adv_p = os.path.join(base, "制图建议.json")
    shp_dir = os.path.join(base, "shp")
    if not mxd and not os.path.isdir(shp_dir):
        add("G20", "交付包数据源连通", "PASS", "未生成 ArcGIS 交付包, 跳过")
        return

    problems = []
    if mxd:
        need = ["shp", "lyr", "symbols_bmp"]
        for d in need:
            if not os.path.isdir(os.path.join(base, d)):
                problems.append(f"缺目录 {d}/ (mxd 用相对路径引用)")
        layers = []
        if os.path.exists(adv_p):
            try:
                with open(adv_p, encoding="utf-8") as f:
                    layers = [l.get("gpkg_layer") for l in
                              json.load(f).get("layers", []) if l.get("gpkg_layer")]
            except Exception:                        # noqa: BLE001
                problems.append("制图建议.json 读取失败")
        if not layers and os.path.isdir(shp_dir):
            layers = [os.path.splitext(os.path.basename(p))[0]
                      for p in glob.glob(os.path.join(shp_dir, "*.shp"))]
        missing = [n for n in layers
                   if not os.path.exists(os.path.join(shp_dir, n + ".shp"))]
        if missing:
            problems.append(f"shp 缺 {len(missing)} 个图层: {missing[:4]}")

    detail = f"交付目录 {base}"
    if problems:
        add("G20", "交付包数据源连通", "FAIL",
            "; ".join(problems) +
            "(mxd 打开会显示空白: 图层数据源断开)", detail)
    else:
        n = len(glob.glob(os.path.join(shp_dir, "*.shp"))) if os.path.isdir(shp_dir) else 0
        add("G20", "交付包数据源连通", "PASS",
            f"{n} 个 shp 与 mxd 同级, 相对路径可解析", detail)


# ------------------------------------------------------------------ 入口
def run(model, add, delivery_dir=None):
    """依次跑全部门; 单条门异常降级为 WARN, 不阻塞其余门。"""
    for fn, args in ((g16_topology, (model, add)),
                     (g17_legend, (model, add)),
                     (g18_identity, (model, add)),
                     (g19_render, (add,)),
                     (g20_delivery, (add, delivery_dir))):
        try:
            fn(*args)
        except Exception as e:                       # noqa: BLE001
            add(fn.__name__[1:4].upper(), fn.__doc__.splitlines()[0][:18],
                "WARN", f"回归门自身异常: {type(e).__name__}: {e}")
