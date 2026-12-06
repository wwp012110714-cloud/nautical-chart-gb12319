# -*- coding: utf-8 -*-
"""
工作流一键运行: 阶段⓪→⑩ 全流程编排
====================================
  ⓪ new_chart          制图任务书(先问清楚, 再动手画; 单独执行)
  ① fetch_public_data  公开数据获取 (GEBCO/OSM/OpenSeaMap, 带缓存)
  ② build_features     要素构建 (岸线拓扑/水深/等深线/置信度/落盘前断言)
  ③ render_chart       GB 12319 图式渲染 (PNG/SVG/PDF)
  ④ qa_check           质检 (21 项质量门, 含 5 项回归门)
  ⑤ export_geojson     数据导出 (GeoJSON)
  ⑥ arcgis_bridge      ArcGIS 数据包
  ⑦ arcgis_render      ArcMap 四阶段成图 (可选)
  ⑧ make_webmap        交互式网页海图
  ⑨ 终检              全产物重跑质检(--strict) + 回归门自测
  ⑩ 回归门自测         防漏报

用法:
  python run_all.py                 # 全量运行
  python run_all.py --fetch         # 强制重新抓取公开数据
  python run_all.py --incremental   # 增量: 输入未变的阶段自动跳过

出完图后打包交付:
  python pipeline/package_delivery.py --dest "D:/交付/某港湾图"
"""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
PY = sys.executable

# (显示名, 脚本, 固定参数, 缓存键)
STAGES = [
    ("① 公开数据获取", "fetch_public_data.py", [], "① 公开数据获取"),
    ("② 要素构建", "build_features.py", [], "② 要素构建"),
    ("③ GB12319 渲染(快速预览)", "render_chart.py", [], "③ GB12319 渲染"),
    ("④ 质检", "qa_check.py", [], "④ 质检"),
    ("⑤ GeoJSON 导出", "export_geojson.py", [], "⑤ GeoJSON 导出"),
    ("⑥ ArcGIS 数据包", "arcgis_bridge.py", [], "⑥ ArcGIS 数据包"),
    ("⑦ ArcGIS 智能制图", "arcgis_render.py", [], "⑦ ArcGIS 智能制图"),
    ("⑧ 动态海图", "make_webmap.py", [], "⑧ 动态海图"),
    ("⑨ 终检(21 项质量门, 含回归门)", "qa_check.py", ["--strict"], "⑨ 终检"),
    ("⑩ 回归门自测(防漏报)", "selftest.py", [], "⑩ 回归门自测"),
]
OPTIONAL = {"arcgis_render.py"}   # 环境缺失时跳过(exit 2), 失败仅告警


def main():
    incremental = "--incremental" in sys.argv
    fetch = "--fetch" in sys.argv
    t0 = time.time()
    try:
        spec = __import__("spec")
        s = spec.load()
        print(f"\n[阶段⓪ 规格] {s['title']} | {s['chart_type']} | "
              f"1:{s['scale_denom']} | 安全水深 {s['safety_depth_m']}m | "
              f"hash {s['spec_hash']}")
    except Exception as e:                           # noqa: BLE001
        print(f"[run_all] 规格加载失败: {e}")
        sys.exit(1)

    if incremental:
        import stage_cache
        print("[run_all] 增量模式: 输入未变的阶段将跳过")

    for name, script, args, key in STAGES:
        if script == "fetch_public_data.py":
            args = ["--fetch"] if fetch else []
        skip, reason = False, ""
        if incremental:
            skip, reason = stage_cache.should_skip(key, force=fetch
                                                   and script == "fetch_public_data.py")
        print(f"\n{'=' * 56}\n  {name}  ({script})")
        if skip:
            print(f"  ↷ 跳过: {reason}\n{'=' * 56}")
            continue
        print(f"{'=' * 56}")
        r = subprocess.run([PY, os.path.join(HERE, script)] + args)
        if incremental:
            stage_cache.mark(key, ok=r.returncode == 0, note=f"exit {r.returncode}")
        if r.returncode == 2 and script in OPTIONAL:
            print(f"[run_all] 阶段跳过(环境缺失): {name}")
            continue
        if r.returncode != 0:
            if script in OPTIONAL:
                print(f"[run_all] ⚠ 可选阶段失败(其余产出不受影响): {name}")
                continue
            # 失败现场快照(失败时才写, 不影响正常流程)
            try:
                import failure_snapshot
                failure_snapshot.capture(name, script, r.returncode)
            except Exception as e:                   # noqa: BLE001
                print(f"[run_all] 失败快照未写入: {e}")
            print(f"[run_all] 阶段失败: {name}, 中止")
            sys.exit(1)
    print(f"\n{'=' * 56}\n  全流程完成, 用时 {time.time() - t0:.1f}s")
    print("  产出目录: output/")
    if incremental:
        print("  增量缓存: data/stage_cache.json (--fetch 会强制刷新数据阶段)")
    print(f"{'=' * 56}")


if __name__ == "__main__":
    main()
