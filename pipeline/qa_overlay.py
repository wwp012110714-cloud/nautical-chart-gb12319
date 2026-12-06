# -*- coding: utf-8 -*-
"""验收模式数据 —— 把质检判定从 HTML 报告搬到图上。

qa_check.py 的报告告诉人"哪条门 FAIL", 但评审者在图上看不到问题在哪。
本模块把可定位的判定(落陆水深点、自相交岸线、陆海互压面)转成 GeoJSON,
把纯文本判定(图例/图名/配色/交付)转成问题清单, 一起交给 make_webmap.py
内嵌到网页。网页用"验收模式"开关叠加红色标记, 做到所见即所检。
"""
from __future__ import print_function

import json
import os

import config


def _fc(name, features):
    return {"type": "FeatureCollection", "name": name, "features": features}


def _pt(lon, lat, props):
    return {"type": "Feature", "geometry": {"type": "Point",
            "coordinates": [lon, lat]}, "properties": props}


def _line(pts, props):
    coords = [list(p) for p in pts]
    if coords and coords[0] != coords[-1]:
        coords.append(coords[0])
    return {"type": "Feature", "geometry": {"type": "LineString",
            "coordinates": coords}, "properties": props}


def build(model, qa_path=None):
    """返回 (overlay_data, issues)。overlay_data 的 key 以 qa_ 开头。"""
    qa_path = qa_path or os.path.join(config.OUTPUT_DIR, "qa_report.json")
    report = {}
    if os.path.exists(qa_path):
        try:
            with open(qa_path, encoding="utf-8") as f:
                report = json.load(f)
        except Exception:                            # noqa: BLE001
            pass
    checks = report.get("checks", [])

    # G6 落陆水深点(按射线法再算一次, 拿到坐标)
    land = [r["ring"] for r in model.get("rings", []) if r["kind"] == "land"]

    def inside(lon, lat, ring):
        hit = False
        n = len(ring)
        for i in range(n):
            x1, y1 = ring[i]
            x2, y2 = ring[(i + 1) % n]
            if (y1 > lat) != (y2 > lat):
                if lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
                    hit = not hit
        return hit

    dropped = []
    for s in model.get("soundings", []):
        if any(inside(s["lon"], s["lat"], r) for r in land):
            dropped.append(_pt(s["lon"], s["lat"],
                               {"gate": "G6", "label": f"落陆水深 {s['depth']}m"}))

    # G16 自相交/无效环 -> 红线
    invalid = []
    try:
        from shapely.geometry import Polygon
        from shapely.validation import explain_validity
        for i, r in enumerate(model.get("rings", [])):
            ring = r["ring"]
            if len(ring) < 4:
                continue
            p = Polygon(ring)
            if not p.is_valid or not p.exterior.is_simple:
                invalid.append(_line(ring, {"gate": "G16",
                                            "label": f"环#{i} {explain_validity(p)}"}))
    except Exception:                                # noqa: BLE001
        pass

    overlay = {
        "qa_land_soundings": _fc("落陆水深点", dropped),
        "qa_invalid_rings": _fc("无效岸线环", invalid),
    }

    issues = []
    for c in checks:
        if c.get("level") not in ("FAIL", "WARN"):
            continue
        issues.append({"id": c["id"], "level": c["level"],
                       "name": c["name"], "message": c["message"],
                       "detail": c.get("detail", "")})
    summary = report.get("summary", {})
    return overlay, issues, summary


QA_CSS = """
#qa-panel{right:18px;top:18px;width:290px;max-height:calc(100vh - 290px);
  overflow-y:auto;display:none}
#qa-panel h2{font-family:var(--serif);font-size:14px;margin:0 0 8px;color:var(--ink)}
.qa-item{padding:6px 0;border-bottom:1px dashed #d6dde2;font-size:11.5px}
.qa-item b{font-size:10px;padding:1px 6px;border-radius:8px;margin-right:4px}
.qa-FAIL b{background:#cf222e;color:#fff}
.qa-WARN b{background:#9a6700;color:#fff}
.qa-item .msg{color:#3a4650;line-height:1.4}
.qa-item .det{color:#8b949e;font-size:10px;margin-top:2px}
"""

QA_HTML = """
<div class="panel paper" id="qa-panel">
  <h2>验收模式 · 质检判定</h2>
  <div id="qa-list"></div>
</div>
"""

QA_CHIP = ('  <button class="chip" data-layer="qa" aria-pressed="false">'
           '验收模式</button>\n')

QA_JS = """
/* 验收模式: 把质检判定叠加到图上 */
const QA = __QA_DATA__;
const QA_ISSUES = __QA_ISSUES__;
(function () {
  const list = document.getElementById('qa-list');
  if (list && QA_ISSUES && QA_ISSUES.length) {
    list.innerHTML = QA_ISSUES.map(i =>
      '<div class="qa-item qa-' + i.level + '"><b>' + i.level + '</b>' +
      i.id + ' ' + i.name + '<div class="msg">' + i.message + '</div>' +
      (i.detail ? '<div class="det">' + i.detail + '</div>' : '') + '</div>'
    ).join('');
  } else if (list) {
    list.innerHTML = '<div class="qa-item"><div class="msg">' +
      '当前质检无 FAIL / WARN 项。</div></div>';
  }
})();
"""
