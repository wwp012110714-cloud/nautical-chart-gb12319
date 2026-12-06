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
.venv/bin/python pipeline/run_all.py --incremental  # 跳过输入未变的阶段

# AI 工作台(实时进度/阶段汇报/检查点修改)
.venv/bin/python workbench/server.py --port 8765   # 浏览器打开 http://127.0.0.1:8765/
```

> 没有任务书时 `run_all.py` 使用演示默认图幅（岱山，仅用于体验流程），
> 并打印提示。**工作流不会在你没说清"画哪里、什么要求"之前自作主张出图。**

产出在 `output/`：

| 文件 | 说明 |
|---|---|
| `海图_GB12319_演示图.png / .svg / .pdf` | GB 12319 图式海图（岱山长涂港及附近水域 1:50 000） |
| `质检报告.html` / `qa_report.json` | 20 项质量门结果（当前 19 PASS / 1 WARN / 0 FAIL） |
| `chart_features.geojson` / `chart_soundings.geojson` | 结构化要素数据（GB 分类编码） |
| `webmap.html` | 动态海图（灯质闪烁模拟/潮汐安全水深分析/图层开关，单文件双击即开） |

## 回归防护（防的不是新 bug，是旧 bug 复发）

这套工作流把踩过的五个坑做成了自动门，全流程终检会硬拦：
岸线自相交/海陆互压、图例多列本图没有的符号、图名图号写死演示值、
成图整幅单一色、交付包 mxd 数据源断链。细节与根因见
[`docs/07-回归防护清单.md`](docs/07-回归防护清单.md)。

```bash
# 质检 20 项（含 G16~G20 回归门），有 FAIL 以退出码 2 结束
.venv/bin/python pipeline/qa_check.py --strict

# 回归门自己是否还有效：用历史事故当输入，6 个场景必须全部报警
.venv/bin/python pipeline/selftest.py

# 打包交付：目录结构写死在代码里（mxd 与 shp 同级），自动 MD5 + G20 自检
.venv/bin/python pipeline/package_delivery.py --dest "D:/交付/某港湾图"
```

**不要手工复制交付包**——`海图工程.mxd` 用相对路径引用同级 `shp\`，
手工打包很容易多套一层目录，mxd 打开就是一片空白。

## ArcMap 出图（四阶段，可选）

有 ArcGIS Desktop 10.8 的机器上，阶段⑦会自动调本地 ArcMap 出专业成图；
也可手动按顺序跑（顺序不能换）：

```bat
C:\Python27\ArcGIS10.8\python.exe arcgis\make_chart_arcmap_arcpy.py  :: ① 图框 / 比例尺 / 图层
C:\Python27\ArcGIS10.8\python.exe arcgis\apply_symbols_ao.py         :: ② GB 符号 + 注记
C:\Python27\ArcGIS10.8\python.exe arcgis\layout_ao.py                :: ③ 图廓 / 图名 / 图例
C:\Python27\ArcGIS10.8\python.exe arcgis\finalize_extent.py          :: ④ 重钉图框 + 导出
C:\Python27\ArcGIS10.8\python.exe arcgis\check_mxd.py                :: 体检(只读)
```

为什么 ④ 不能省：②③ 用 ArcObjects 打开并保存文档后，ArcMap 会把数据框重置成
"所有图层外包络"，比例尺从 1:50 000 漂到 1:70 129；④ 重新钉一遍再导出才准。
符号与网页同源（同一批 GB 绘图函数 → BMP → `PictureMarkerSymbol`），形状一致。
细节与踩坑记录见 `arcgis/README_ArcMap本地出图.md`。

## 目录结构

```
pipeline/            任务书+八阶段流水线
  config.py          图幅/图式/数据源配置（改这里换图幅）
  fetch_public_data.py  ① GEBCO/OSM/OpenSeaMap 获取(缓存+多镜像)
  build_features.py  ② 统一要素模型(岸线拓扑/水深/等深线/航标映射)
  gb12319.py         GB 12319 图式引擎(符号库+注记规则)
  render_chart.py    ③ 渲染(分层设色+图廓整饰)
  qa_check.py        ④ 20 项质量门(含 5 项回归门)
  gates_regression.py  回归门 G16~G20(岸线/图例/图名/成图配色/交付包)
  legend.py          图例唯一清单(只列本图实际出现的符号)
  selftest.py        回归门自测(用历史事故当输入, 门必须报警)
  package_delivery.py  交付打包(mxd 与 shp 同级, 自动 MD5 + G20 自检)
  export_geojson.py  ⑤ GeoJSON 导出
  arcgis_bridge.py   ⑥ ArcGIS 数据包(制图决策书+shp/gpkg/符号)
  arcgis_render.py   ⑦ ArcGIS 智能制图(自动调用本地 ArcMap/Pro, 无环境跳过)
  make_webmap.py     ⑧ 动态海图(基于 ArcMap 成图底图, 夜航舰桥 UI)
  run_all.py         一键编排(十阶段)
arcgis/              ArcGIS 生产端(智能制图直接在 ArcGIS 里发生)
  chart_frame.py        ★ 图框几何唯一来源(比例尺/图面尺寸/投影中心)
  make_chart_arcmap_arcpy.py  ① 图框+严格比例尺+图层(arcpy.mapping)
  apply_symbols_ao.py         ② GB 符号+注记(ArcObjects)
  layout_ao.py                ③ 图廓/图名/图例/比例尺条(ArcObjects)
  finalize_extent.py          ④ 重钉图框+导出 PDF/TIF/PNG(300dpi)
  check_mxd.py          成图体检(只读: 比例尺/图框/四角/图层)
  repair_mxd.py         mxd 数据源断链修复(按同级 shp\ 重连)
  GB12319智能制图.pyt     ArcToolbox 工具箱: 双击一键智能制图/数据准备
  make_chart_arcmap.py  旧版成图核心(仅参考)
  make_chart_pro.py     ArcGIS Pro 版(arcpy.mp, 备用)
  publish_agol.py       ArcGIS Online 发布(REST)
data/                要素模型 + 数据缓存
output/              全部产物(可再生; 仓库仅跟踪样例图与 webmap.html 供下载)
docs/                01 总体设计 / 02 GB12319 知识库 / 03 公开数据源
                     04 skill 集成清单 / 05 新手学习路径 / 06 ArcGIS 联动
                     07 回归防护清单(踩过的坑与自动门)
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
- 想知道**哪些坑已经踩过、门是怎么加的** → `docs/07-回归防护清单.md`
- 想知道**这轮流程优化与怎么用 AI 工作台** → `docs/08-流程优化与AI工作台.md`
