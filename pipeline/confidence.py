# -*- coding: utf-8 -*-
"""数据置信度分层 —— 把"精度存疑"从报告里的 WARN 变成图面可追溯的事实。

分级(与 GB 12319 / IHO S-4 的资料说明惯例一致):
  high    实测/官方海道测量数据(本工作流暂无此类输入)
  medium  OSM / OpenSeaMap 等公开矢量数据: 位置可靠, 但覆盖稀疏、非官方测绘
  low     GEBCO 450m 网格及其派生: 只能作示意, 不能用于 1:5 万航行
  demo    演示要素(模拟航保通告): 非真实存在

写入位置:
  - 每个 feature / sounding / contour / ring 的 confidence 字段
  - model["meta"]["data_quality"]: 各级计数 + 图面声明文本
各渲染端(静态图/网页/GeoJSON/ArcGIS 制图建议)统一读取这两处,
避免"报告里说精度不够、图面上却看不出来"。
"""
from __future__ import print_function

LEVELS = ("high", "medium", "low", "demo")
LABELS = {"high": "实测", "medium": "公开矢量", "low": "低精度示意", "demo": "演示"}
COLORS = {"high": "#1a7f37", "medium": "#9a6700", "low": "#cf222e", "demo": "#6e7781"}


def grade(source=""):
    s = (source or "").lower()
    if "演示" in s or "demo" in s or "通告解析" in s:
        return "demo"
    if "gebco" in s or "网格" in s or "派生" in s or "示意" in s or "缓冲" in s:
        return "low"
    if "openseamap" in s or "openstreetmap" in s or "osm" in s:
        return "medium"
    return "medium"


def annotate(model):
    """原地标注置信度, 返回 meta.data_quality 摘要。"""
    counts = {k: 0 for k in LEVELS}

    def mark(item, default_source=""):
        c = grade(item.get("source") or default_source)
        item["confidence"] = c
        counts[c] += 1
        return c

    for group in ("aids", "derived", "demo"):
        for f in model.get(group, []):
            mark(f)
    for s in model.get("soundings", []):
        mark(s, "GEBCO 2020")
    for c in model.get("contours", []):
        mark(c, "GEBCO 2020 派生")
    for r in model.get("rings", []):
        r["confidence"] = "medium"       # OSM 岸线; 海域面为图幅裁切结果

    import config
    note = ("资料精度声明: 岸线/航标来自 OSM/OpenSeaMap(公开矢量, 非官方测绘); "
            "水深与等深线来自 GEBCO 网格(约 450 m), 在 1:%s 图上仅作示意; "
            "图中派生要素为推断结果。本图为作业演示, 不得用于航海。"
            % format(config.CHART.get("scale_denom", 50000), ","))
    dq = {"levels": counts, "note": note,
          "bathymetry": {"source": "GEBCO 2020", "resolution_m": 450,
                         "confidence": "low"},
          "coastline": {"source": "OSM (ODbL)", "confidence": "medium"},
          "usable_for_navigation": False}
    model.setdefault("meta", {})["data_quality"] = dq
    return dq


def legend_html(dq):
    """网页图例末尾的精度说明行(由 make_webmap 插入)。"""
    levels = dq.get("levels", {})
    chips = "".join(
        '<span class="qc" style="border-color:%s;color:%s">%s %d</span>'
        % (COLORS[k], COLORS[k], LABELS[k], levels.get(k, 0))
        for k in LEVELS if levels.get(k, 0))
    return ('<div class="lg-row qc-row"><span>资料精度</span>'
            '<span class="qc-list">%s</span></div>' % chips)


if __name__ == "__main__":
    import json
    import os
    import config
    p = os.path.join(config.DATA_DIR, "features.json")
    m = json.load(open(p, encoding="utf-8"))
    print(json.dumps(annotate(m), ensure_ascii=False, indent=2))
