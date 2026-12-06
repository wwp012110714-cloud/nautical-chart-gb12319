# -*- coding: utf-8 -*-
"""落盘前断言 —— 把回归门从"出图后检查"前移到"建模时拦截"。

背景: G16~G20 原来在 qa_check.py(阶段④/⑨)才跑, 发现岸线自相交/陆海
互压时已白跑渲染、ArcGIS 四阶段。这里复用同一套判据, 在 build_features
写 features.json 之前先判定: 只要有一条 FAIL, 就不落盘、直接中止。

注意: 只跑"不依赖渲染产物"的门(G6/G12/G16/G17/G18 的源码部分);
G19(成图配色)与 G20(交付包连通)仍需产物存在, 留在 qa_check.py。
所有结果写入 data/preflight_report.json, 供工作台/审计追踪。
"""
from __future__ import print_function

import json
import os
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import config
import gates_regression

REPORT = os.path.join(config.DATA_DIR, "preflight_report.json")


class PreflightError(RuntimeError):
    """落盘前断言未通过。"""


def _check_model_only(model, add):
    """不依赖渲染产物的门: G6 落陆 / G12 安全等深线 / G16 拓扑 / G17 图例覆盖。"""
    ch = config.CHART
    # G6 水深落陆(射线法, 与 qa_check.G6 同算法)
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

    bad = [s for s in model.get("soundings", [])
           if any(inside(s["lon"], s["lat"], r) for r in land)]
    add("G6", "水深落陆(前置)", "PASS" if not bad else "FAIL",
        f"{len(model.get('soundings', []))} 点 / 落陆 {len(bad)}",
        "; ".join(f"({b['lon']:.3f},{b['lat']:.3f})" for b in bad[:5]))

    levels = [c["level"] for c in model.get("contours", [])]
    ok = ch["safety_depth_m"] in levels
    add("G12", "安全等深线(前置)", "PASS" if ok else "FAIL",
        f"安全水深 {ch['safety_depth_m']}m / 层级 {levels}")

    gates_regression.g16_topology(model, add)

    feats = (model.get("aids", []) + model.get("derived", []) +
             model.get("demo", []))
    types = {f.get("type") for f in feats if f.get("type")}
    spec_types = {p[0] for p in gates_regression.legend.POINT_SPEC}
    spec_types |= {p[0] for p in gates_regression.legend.AREA_SPEC}
    unmapped = sorted(types - spec_types)
    add("G17", "图例覆盖(前置)", "WARN" if unmapped else "PASS",
        f"{len(types)} 类要素 / {len(unmapped)} 类未定义图例",
        ", ".join(unmapped))


def run(model, strict=True):
    """返回 (checks, summary); strict=True 时 FAIL 直接抛 PreflightError。"""
    checks = []

    def add(cid, name, level, msg, detail=None):
        checks.append({"id": cid, "name": name, "level": level,
                       "message": msg, "detail": detail or ""})

    _check_model_only(model, add)
    # G18 的源码硬编码检查在落盘前也做一次(此时无需网页/制图建议产物)
    gates_regression.g18_identity(model, add)
    summary = {"PASS": 0, "WARN": 0, "FAIL": 0}
    for c in checks:
        summary[c["level"]] += 1

    report = {"summary": summary, "checks": checks,
              "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "spec_hash": config.SPEC.get("spec_hash", ""),
              "stage": "② 要素构建(落盘前)"}
    with open(REPORT, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    for c in checks:
        mark = {"PASS": "✓", "WARN": "△", "FAIL": "✗"}[c["level"]]
        print(f"  {mark} [前置] {c['id']} {c['name']}: {c['message']}")
    print(f"[preflight] PASS {summary['PASS']} / WARN {summary['WARN']} / "
          f"FAIL {summary['FAIL']}")

    if strict and summary["FAIL"]:
        bad = [c for c in checks if c["level"] == "FAIL"]
        raise PreflightError("落盘前断言未通过: " +
                             "; ".join(f"{c['id']} {c['message']}" for c in bad))
    return checks, summary


if __name__ == "__main__":
    p = os.path.join(config.DATA_DIR, "features.json")
    if not os.path.exists(p):
        print("[preflight] 尚无 features.json, 请先跑 build_features.py")
        sys.exit(1)
    with open(p, encoding="utf-8") as f:
        m = json.load(f)
    try:
        run(m, strict=False)
    except Exception as e:                       # noqa: BLE001
        print("[preflight]", e)
        sys.exit(2)
