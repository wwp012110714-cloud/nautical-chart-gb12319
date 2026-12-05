# AI 海图制图工作流智能体（GB 12319-2022）

从公开数据到专业海图产品的六阶段流水线：**数据获取 → 要素建模 → 图式渲染 → 质检 → 交付**。
图式依据 GB 12319-2022《中国海图图式》，输出 PNG/SVG/PDF 海图 + 质检报告 + GeoJSON + 交互式网页海图。

> ⚠ **合规声明**：本项目输出为工作流演示产品，**不得用于航海**；正式航海图出版须测绘资质与实测数据。

## 快速开始

```bash
python3 -m venv .venv
.venv/bin/pip install numpy pillow matplotlib geopandas
# 中文字体已内置(assets/fonts/), 无需额外下载, 中文注记开箱正常

# 第一步: 制图任务书(先问清楚画哪里、什么要求, 再动手画)
.venv/bin/python pipeline/new_chart.py --place "舟山 沈家门" --run
#   或交互式问答: python pipeline/new_chart.py

# 之后重跑/换数据:
.venv/bin/python pipeline/run_all.py          # 按任务书一键出图
.venv/bin/python pipeline/run_all.py --fetch  # 强制刷新公开数据
```

> 没有任务书时 `run_all.py` 使用演示默认图幅（岱山，仅用于体验流程），
> 并打印提示。**工作流不会在你没说清"画哪里、什么要求"之前自作主张出图。**

产出在 `output/`：

| 文件 | 说明 |
|---|---|
| `海图_GB12319_演示图.png / .svg / .pdf` | GB 12319 图式海图（岱山长涂港及附近水域 1:50 000） |
| `质检报告.html` / `qa_report.json` | 15 项质量门结果（当前 14 PASS / 1 WARN / 0 FAIL） |
| `chart_features.geojson` / `chart_soundings.geojson` | 结构化要素数据（GB 分类编码） |
| `webmap.html` | 动态海图（灯质闪烁模拟/潮汐安全水深分析/图层开关，单文件双击即开） |

## 目录结构

```
pipeline/            任务书+八阶段流水线
  config.py          图幅/图式/数据源配置（改这里换图幅）
  fetch_public_data.py  ① GEBCO/OSM/OpenSeaMap 获取(缓存+多镜像)
  build_features.py  ② 统一要素模型(岸线拓扑/水深/等深线/航标映射)
  gb12319.py         GB 12319 图式引擎(符号库+注记规则)
  render_chart.py    ③ 渲染(分层设色+图廓整饰)
  qa_check.py        ④ 15 项质量门
  export_geojson.py  ⑤ GeoJSON 导出
  arcgis_bridge.py   ⑥ ArcGIS 数据包(制图决策书+shp/gpkg/符号)
  arcgis_render.py   ⑦ ArcGIS 智能制图(自动调用本地 ArcMap/Pro, 无环境跳过)
  make_webmap.py     ⑧ 动态海图(基于 ArcMap 成图底图, 夜航舰桥 UI)
  run_all.py         一键编排(八阶段)
arcgis/              ArcGIS 生产端(智能制图直接在 ArcGIS 里发生)
  GB12319智能制图.pyt    ★ ArcToolbox 工具箱: 双击一键智能制图/数据准备
  make_chart_arcmap.py  成图核心(arcpy.mapping, Desktop 10.x)
  make_chart_pro.py     ArcGIS Pro 版(arcpy.mp, 备用)
  publish_agol.py       ArcGIS Online 发布(REST)
data/                要素模型 + 数据缓存
output/              全部产物(可再生; 仓库仅跟踪样例图与 webmap.html 供下载)
docs/                01 总体设计 / 02 GB12319 知识库 / 03 公开数据源
                     04 skill 集成清单 / 05 新手学习路径
skills/              自研技能 nautical-chart-gb12319（Agent 工作流载体）
.agents/skills/      find-skills 安装的技能(maplibre/quality-gates/geopandas/管线)
```

## 数据来源与署名

- 水深：GEBCO 2020（15″ 网格，经 OpenTopoData）
- 岸线：© OpenStreetMap contributors (ODbL)，经 Overpass API
- 航标：OpenSeaMap（ODbL）/ 中国海事局通告示例
- 碍航物与部分航标为**演示要素**（模拟航保通告解析结果，已在图面红字披露）

## 文档导航

- 想知道**工作流怎么设计** → `docs/01-工作流总体设计.md`
- 想学**海图专业知识** → `docs/02-GB12319-2022知识库.md` + `docs/05-新手学习路径.md`
- 想换**数据源/图幅** → `docs/03-公开数据源指南.md` + `pipeline/config.py`
- 想看 **find-skills 技能集成** → `docs/04-skill集成清单.md`
- 想让**你的 AI 助手**会这套流程 → `skills/nautical-chart-gb12319/SKILL.md`
