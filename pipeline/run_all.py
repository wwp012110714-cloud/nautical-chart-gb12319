# -*- coding: utf-8 -*-
"""
工作流一键运行: 阶段⓪→⑨ 全流程编排
====================================
  ⓪ new_chart          制图任务书(先问清楚, 再动手画; 单独执行)
  ① fetch_public_data  公开数据获取 (GEBCO/OSM/OpenSeaMap, 带缓存)
  ② build_features     要素构建 (岸线拓扑/水深/等深线/航标映射/演示要素)
  ③ render_chart       GB 12319 图式渲染 (PNG/SVG/PDF)
  ④ qa_check           质检 (20 项质量门, 含 5 项回归门)
  ⑤ export_geojson     数据导出 (GeoJSON)
  ⑥ arcgis_bridge      ArcGIS 数据包
  ⑦ arcgis_render      ArcMap 四阶段成图 (可选)
  ⑧ make_webmap        交互式网页海图
  ⑨ 终检            全产物重跑质检(--strict, 有 FAIL 直接中止) + 回归门自测

用法:
  python run_all.py            # 使用缓存数据(若存在)
  python run_all.py --fetch    # 强制重新抓取公开数据

出完图后打包交付:
  python pipeline/package_delivery.py --dest "D:/交付/某港湾图"
"""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
STAGES = [
    ("① 公开数据获取", "fetch_public_data.py", []),
    ("② 要素构建", "build_features.py", []),
    ("③ GB12319 渲染(快速预览)", "render_chart.py", []),
    ("④ 质检", "qa_check.py", []),
    ("⑤ GeoJSON 导出", "export_geojson.py", []),
    ("⑥ ArcGIS 数据包", "arcgis_bridge.py", []),
    ("⑦ ArcGIS 智能制图", "arcgis_render.py", []),   # 可选阶段
    ("⑧ 动态海图(基于ArcMap成图)", "make_webmap.py", []),
    # ⑨ 必须在所有产物生成之后再检一遍: 回归门要看 png/webmap.html/制图建议.json
    ("⑨ 终检(20 项质量门, 含回归门)", "qa_check.py", ["--strict"]),
    ("⑩ 回归门自测(防漏报)", "selftest.py", []),
]
OPTIONAL = {"arcgis_render.py"}   # 环境缺失时跳过(exit 2), 失败仅告警


def main():
    extra = ["--fetch"] if "--fetch" in sys.argv else []
    t0 = time.time()
    # 阶段⓪ 制图任务书状态
    try:
        sys.path.insert(0, HERE)
        import config
        if config.BRIEF:
            b = config.BRIEF
            print(f"\n[阶段⓪ 任务书] {b.get('place', b.get('title'))} | "
                  f"{b.get('chart_type', '')} | 1:{b.get('scale_denom', '')} | "
                  f"安全水深 {b.get('safety_depth_m')}m | {b.get('created_at', '')}")
        else:
            print("\n[阶段⓪ 任务书] 未发现 data/brief.json, 使用演示默认图幅(岱山)。")
            print("  绘制新图请先: python pipeline/new_chart.py  (先问清楚, 再动手画)")
    except Exception:
        pass
    for name, script, args in STAGES:
        if script == "fetch_public_data.py":
            args = extra
        print(f"\n{'=' * 56}\n  {name}  ({script})\n{'=' * 56}")
        r = subprocess.run([PY, os.path.join(HERE, script)] + args)
        if r.returncode == 2 and script in OPTIONAL:
            print(f"[run_all] 阶段跳过(环境缺失): {name}")
            continue
        if r.returncode != 0:
            if script in OPTIONAL:
                print(f"[run_all] ⚠ 可选阶段失败(其余产出不受影响): {name}")
                continue
            print(f"[run_all] 阶段失败: {name}, 中止")
            sys.exit(1)
    print(f"\n{'=' * 56}\n  全流程完成, 用时 {time.time() - t0:.1f}s")
    print("  产出目录: output/")
    print(f"{'=' * 56}")


if __name__ == "__main__":
    main()
