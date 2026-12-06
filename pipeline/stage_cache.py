# -*- coding: utf-8 -*-
"""阶段级内容指纹与增量重跑。

原来只有数据层有缓存; 改一个符号就重跑 ArcMap 四阶段(最慢)。这里给每个
stage 的输入(脚本 + 规格 + 声明的输入文件)算 SHA-256, 上次成功且输入未变
且产物仍在 -> 跳过。指纹与结果写入 data/stage_cache.json, 可审计。

用法:
  python pipeline/stage_cache.py            # 查看当前指纹
  python pipeline/stage_cache.py --clear    # 清空缓存(强制全量)
"""
from __future__ import print_function

import argparse
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import config

CACHE = os.path.join(config.DATA_DIR, "stage_cache.json")

# stage -> (脚本, 输入文件列表, 产物存在性检查)
# 产物用 glob 模式; 全部不存在则视为缓存失效。
STAGE_IO = {
    "① 公开数据获取": ("fetch_public_data.py",
                  ["data/brief.json", "data/spec.json"],
                  ["data/cache/*.json"]),
    "② 要素构建": ("build_features.py",
                ["data/spec.json", "data/cache/*.json",
                 "pipeline/preflight_gates.py", "pipeline/confidence.py"],
                ["data/features.json"]),
    "③ GB12319 渲染": ("render_chart.py",
                  ["data/features.json", "pipeline/gb12319.py", "pipeline/legend.py"],
                  ["output/海图_*.png"]),
    "④ 质检": ("qa_check.py",
             ["data/features.json", "pipeline/gates_regression.py",
              "pipeline/legend.py"],
             ["output/qa_report.json"]),
    "⑤ GeoJSON 导出": ("export_geojson.py", ["data/features.json"],
                  ["output/chart_features.geojson"]),
    "⑥ ArcGIS 数据包": ("arcgis_bridge.py",
                   ["data/features.json", "output/qa_report.json",
                    "arcgis/chart_frame.py"],
                   ["output/arcgis/制图建议.json"]),
    "⑦ ArcGIS 智能制图": ("arcgis_render.py",
                    ["output/arcgis/制图建议.json", "arcgis/layout_ao.py",
                     "arcgis/finalize_extent.py", "arcgis/check_mxd.py"],
                    ["output/arcgis/ArcMap成品图.png"]),
    "⑧ 动态海图": ("make_webmap.py",
                ["data/features.json", "pipeline/legend.py",
                 "pipeline/confidence.py", "output/arcgis/ArcMap成品图.png"],
                ["output/webmap.html"]),
    "⑨ 终检": ("qa_check.py",
             ["data/features.json", "output/webmap.html",
              "output/arcgis/制图建议.json"],
             ["output/qa_report.json"]),
    "⑩ 回归门自测": ("selftest.py",
                ["pipeline/gates_regression.py", "pipeline/legend.py"], []),
}


def _files(pattern):
    import glob
    root = config.ROOT
    out = []
    for p in pattern.replace("\\", "/").split("|"):
        out.extend(sorted(glob.glob(os.path.join(root, p))))
    return [p for p in out if os.path.isfile(p)]


def fingerprint(stage):
    """返回 (sha256, 详情列表); 输入缺失不报错, 记入详情。"""
    import glob
    script, inputs, _outputs = STAGE_IO[stage]
    h = hashlib.sha256()
    paths = [os.path.join(HERE, script), os.path.join(config.ROOT, "data/spec.json")]
    for pat in inputs:
        full = os.path.join(config.ROOT, pat)
        if any(c in pat for c in "*?"):
            paths.extend(sorted(glob.glob(full)))
        else:
            paths.append(full)
    seen, detail = set(), []
    for p in paths:
        if not os.path.isfile(p) or p in seen:
            continue
        seen.add(p)
        st = os.stat(p)
        h.update(p.replace(config.ROOT, ".").encode("utf-8", "ignore"))
        h.update(str(st.st_size).encode())
        try:
            with open(p, "rb") as f:
                h.update(hashlib.sha256(f.read()).digest())
        except Exception:                            # noqa: BLE001
            pass
        detail.append(p.replace(config.ROOT, "."))
    return h.hexdigest()[:20], detail


def outputs_ok(stage):
    _s, _i, pats = STAGE_IO[stage]
    if not pats:
        return True
    import glob
    for pat in pats:
        if not glob.glob(os.path.join(config.ROOT, pat)):
            return False
    return True


def load():
    if os.path.exists(CACHE):
        try:
            with open(CACHE, encoding="utf-8") as f:
                return json.load(f)
        except Exception:                            # noqa: BLE001
            pass
    return {}


def should_skip(stage, force=False):
    """返回 (skip, reason)。force=True 时永不跳过。"""
    if force:
        return False, "强制重跑"
    fp, detail = fingerprint(stage)
    rec = load().get(stage)
    if rec and rec.get("hash") == fp and rec.get("ok") and outputs_ok(stage):
        return True, f"输入未变且产物齐全 ({fp})"
    return False, f"输入变更或产物缺失 ({fp})"


def mark(stage, ok=True, note=""):
    data = load()
    fp, detail = fingerprint(stage)
    data[stage] = {"hash": fp, "ok": bool(ok), "note": note,
                   "inputs": detail,
                   "at": __import__("datetime").datetime.now().isoformat(
                       timespec="seconds")}
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def clear():
    if os.path.exists(CACHE):
        os.remove(CACHE)


def main():
    ap = argparse.ArgumentParser(description="阶段指纹与增量重跑")
    ap.add_argument("--clear", action="store_true")
    args = ap.parse_args()
    if args.clear:
        clear()
        print("[cache] 已清空", CACHE)
        return
    data = load()
    for stage in STAGE_IO:
        fp, detail = fingerprint(stage)
        rec = data.get(stage)
        state = ("命中" if rec and rec.get("hash") == fp and rec.get("ok")
                 and outputs_ok(stage) else "未命中")
        print(f"  {state}  {stage:24s} {fp}  ({len(detail)} 个输入)")


if __name__ == "__main__":
    main()
