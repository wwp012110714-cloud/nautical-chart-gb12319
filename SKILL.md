---
name: nautical-chart-gb12319
description: AI 海图制图工作流智能体(GB 12319-2022 图式)。当用户需要制作/编绘海图、航海图、港湾图, 处理水深/岸线/航标/碍航物数据, 按《中国海图图式》出图, 或对海图要素做质检时使用。覆盖公开数据获取(GEBCO/OSM/OpenSeaMap)、要素建模、GB 12319 符号化渲染、质检、GeoJSON 导出、交互式网页海图全流程。
---

# nautical-chart-gb12319 · 海图制图工作流智能体

按 **GB 12319-2022《中国海图图式》** 编绘海图的标准作业流程。
所有步骤均有可执行脚本 + 质量门, 输出可直接交付。

## 何时使用

- 用户要"画一张海图 / 港湾图 / 航行图", 或把水深、岸线、航标数据可视化成专业海图
- 需要按 GB 12319 图式校核海图要素(基准面、灯质、底质、注记、图廓整饰)
- 需要从公开数据源生成海图产品(PNG/PDF/GeoJSON/网页图)

## 标准作业流程(先任务书, 后八阶段)

**铁律: 未确认制图任务书之前, 禁止出图。** 用户没有明确图幅与要求时,
不要用任何默认/演示图幅直接绘制——先收集任务书(阶段⓪):

```bash
python pipeline/new_chart.py --place "地名"      # 交互式任务书问答
python pipeline/new_chart.py                     # 无参数=完整问答
python pipeline/new_chart.py ... --run           # 任务书+全流程一起
python pipeline/run_all.py                       # 按现有任务书出图
```

**任务书五问**(缺一不可; 方法论已内联, 不依赖其他技能是否加载; 完整版见
仓库内置的 .agents/skills/to-questionnaire 与 to-spec):

> 提问方法(源自 to-questionnaire): 只问对方答得出的, 按重要性排序,
> 每项"说不清"都要变成可选项+默认值; 一次问完五问, 不要挤牙膏式追问。
> 合成方法(源自 to-spec): 把对话综合成结构化任务书(不做二次访谈),
> 字段齐全但不臆造——用户没说的用行业默认值并标注"默认"。

1. 在哪里? 地名或经纬度范围(地名自动地理编码定图幅, Nominatim/Photon)
2. 什么图? 港湾图/航道图/锚地图/海区概览图 -> 决定默认比例尺
3. 多大船? 吃水 -> 安全水深(安全等深线与警示)
4. 重点什么? 特殊要求(碍航物/航道/禁航区…)
5. 出什么? 静态图/动态网页/GeoJSON/ArcGIS 成图

任务书写入 data/brief.json(config 自动加载, 图幅/图名/比例尺/安全水深随之更新,
演示要素自动清零, 数据缓存按图幅失效并重新抓取)。任务书未生成时 run_all
使用演示默认图幅(岱山), 且会打印醒目提示。

| 阶段 | 脚本 | 输入 | 输出 | 质量门 |
|---|---|---|---|---|
| ① 公开数据获取 | `fetch_public_data.py` | bbox(config.py) | GEBCO 水深网格 / OSM 岸线 / OpenSeaMap 航标 | 源可用性+缓存 |
| ② 要素构建 | `build_features.py` | 阶段①缓存 + 演示要素 | `data/features.json` 统一要素模型 | 岸线拓扑/落陆吸附 |
| ③ 图式渲染 | `render_chart.py` | features.json | PNG / SVG / PDF 海图 | 图廓整饰齐全 |
| ④ 质检 | `qa_check.py` | features.json + config | `qa_report.json` + 质检报告.html | 21 项检查(G1~G21), FAIL 清零 |
| ⑤ 数据导出 | `export_geojson.py` | features.json | chart_features/soundings.geojson | 坐标/属性完整性 |
| ⑥ ArcGIS 数据包 | `arcgis_bridge.py` | features.json + qa_report | shp/gpkg/符号PNG + 制图建议.json(智能制图决策书) | 几何类型分层校验 |
| ⑦ ArcGIS 智能制图 | `arcgis_render.py` | 数据包+决策书 | PDF/TIFF/PNG + `海图工程.mxd`(自动调本地 ArcMap 跑四阶段; 无环境跳过) | `arcgis/check_mxd.py`: 比例尺 1:50 000 / 图框 589×312 mm |
| ⑧ 动态海图 | `make_webmap.py` | features.json + ArcMap底图.png | webmap.html(基于 ArcMap 成图的动态海图; 无底图回退矢量模式) | 无头浏览器截图验证 |
| ⑨ 终检 | `qa_check.py --strict` | 全部产物 | 质检报告(覆盖 png/webmap/mxd) | 有 FAIL 直接中止流程 |

### 流程优化与 AI 工作台(2026-12 增补)

- **规格唯一真相源**: `spec.py` 把 `brief.json` 编译为 `data/spec.json`, 图名/图号/
  吃水只在这里定义; 渲染端不得写死(G18 检查)。用户反馈经工作台写回 brief 后
  会自动重编译规格。
- **落盘前断言**: `build_features.py` 写 `features.json` 前先跑
  `preflight_gates.py`(G6/G12/G16/G17/G18), FAIL 直接中止, 不污染后续阶段。
- **置信度**: `confidence.py` 给每个要素打 `high/medium/low/demo`, 图例/图廓/
  GeoJSON/制图建议均显示资料精度; GEBCO 450m 明确标为低精度示意。
- **增量重跑**: `run_all.py --incremental` 用 `stage_cache.py` 的输入哈希跳过
  未变阶段。
- **AI 工作台**: `python workbench/server.py --port 8765` 后浏览器打开。
  实时进度/日志/异常 + 阶段成果汇报 + 三个检查点(确认/改规格/补反馈/重试)。
- **网页验收模式**: `qa_overlay.py` 把落陆水深点与无效岸线画红, 其余判定列面板。
- **图库接边**: `atlas.py --grid 2x2` 生成多分幅与接边检查报告。

详细说明见 `docs/08-流程优化与AI工作台.md`。
| ⑩ 交付打包 | `package_delivery.py --dest` | output/ | 交付文件夹 + 交付说明.txt | MD5 比对 + G20 数据源自检 |

## ⑦ ArcMap 本地出图(四阶段, 顺序不能换)

阶段⑥只到数据包; 真正的专业成图由 `arcgis/` 下四个脚本在 ArcMap 里跑
(用 ArcGIS 自带 `C:\Python27\ArcGIS10.8\python.exe`, 2.7 / 32 位)。
`pipeline/arcgis_render.py` 已把四阶段串成一条链, `run_all.py` 一键跑到底。

| 阶段 | 脚本 | 做什么 | 关键约束 |
|---|---|---|---|
| 1 | `make_chart_arcmap_arcpy.py` | 套 ISO A1 空白模板 → 清版面 → 图框 589×312 mm、严格 1:50 000 → 加 10 图层 → 存 `.mxd` | 模板自动发现; 可用 `ARCGIS_A1_TEMPLATE` 覆盖 |
| 2 | `apply_symbols_ao.py` | ArcObjects 写 GB 符号(填充/线型/PictureMarker 图标)与注记 | 必须先 `import arcpy` 拿许可, 否则全部 E_NOTIMPL |
| 3 | `layout_ao.py` | 自绘图廓、图名、资料表、18 项图例、比例尺条、指北针、制图说明 | 单位毫米, 坐标必须与阶段 1 同源 |
| 4 | `finalize_extent.py` | 重钉图框 → 存盘 → 导出 PDF/TIF/PNG(300 dpi) | 少这一步比例尺必漂 |

单跑: `python pipeline/arcgis_render.py`(无 ArcGIS 的机器 exit 2 跳过, 不影响其余阶段)。

### 图框几何只有一个来源: `arcgis/chart_frame.py`

`SCALE / PAGE_W,H / MAP_L,B,W,H / LON0,LAT0` 全在此。**任何脚本都不许各写一份尺寸**,
否则图框与图廓必然错位。

- 先定图面 589×312 mm, 再按 1:50 000 **反算地理范围**(不是先有经纬度再凑纸面)
- 中心点的墨卡托坐标交给 `projectAs()`; 手写 `R·cosφ₀·ln(tan(...))` 与 ArcGIS 的
  椭球墨卡托差约 9.6 km, 整幅图会偏移
- 版面单位是**毫米**: 10.8 的 `PageSize` 没有 `pageUnits` 属性, 单位靠 A1 尺寸反推,
  别按英寸赋值

### 实测教训(踩过就别再踩)

| 症状 | 根因 | 处理 |
|---|---|---|
| 图面全空白, 比例尺 1:1 682 580 | A1 版面单位是毫米, 代码按英寸赋值 → 数据框压成 23 mm | 版面一律毫米, 尺寸取自 `chart_frame` |
| **陆地压住航道 / 左下大陆整块丢失** | 海岸线按端点硬拼成**自相交大环**, 整环判为陆地; 渲染端 `buffer(0)` 修复后只剩一条斜带 | `build_coast_rings()`: 裁剪→去重→加图廓边→polygonize→逐面按 GEBCO 高程判陆/水; 由 **G16** 硬拦 |
| **网页整幅变米黄, 海岸线横穿水道** | `build_layers()` 把 `kind=water` 的海域环也塞进 land 数据源统一填色 | 陆/水分源: 只有 `kind=land` 填陆地色; 由 **G19** 像素统计兜底 |
| **图例出现图上没有的明礁/暗礁/危险沉船** | 图例从符号库目录整本照抄, 不是"本图符号的说明" | `pipeline/legend.py` 唯一清单, 三端按实际要素过滤; 由 **G17** 硬拦 |
| **图名固定"航道图"、网页图号 GBW-DEMO-001** | 版面脚本与 HTML 模板写死演示值 | 一律取 `config.CHART`(源自 data/brief.json); 由 **G18** 硬拦 |
| **交付包 mxd 打开一片空白(整饰都在)** | mxd 用相对路径 `shp\*.shp`, 手工打包把 shp 放进 `海图数据包\shp` 多一层 | `package_delivery.py` 固定目录结构 + **G20** 校验; 断链用 `arcgis/repair_mxd.py` 重连 |
| 陆地被水蓝盖住, 陆地色 0 像素 | `water.shp` / `land.shp` 是两个各自独立的全幅面, 互相重叠 | 改互补面: 陆地 = 陆域环 − 内部水域环; 海域 = 图幅矩形 − 陆地(在 `arcgis_bridge.py` 生成) |
| 出图变 1:70 129 | ArcObjects 打开再保存, 数据框被重置成"所有图层外包络" | 阶段 4 重钉图框后再导出 |
| 水深注记印两遍、满图 `sounding`/`contour` | arcpy `labelClasses` 与 ArcObjects `AnnotationProperties` 各一套; 默认标注类把 `gb_type` 当表达式 | 只留 AO 一套; `set_label()` 先 `coll.Clear()` |
| 航标只剩小圆点 | ① PNG 带 alpha 不被 10.x 支持 ② 图标只占画布一角 ③ `ScaleSymbols` 缩图 | 白底 BMP + 白色设透明色; 按 alpha bbox 裁剪方形化; `ScaleSymbols=False`, 尺寸 10–13 pt |

**改完必跑回归自测**: `python pipeline/selftest.py` —— 它把上面这些事故重演一遍,
6 个场景必须全部报警; 有门没报警说明防护失效, 先修门再出图。


### 符号/图例必须与网页同源

- `symbols_bmp/*.bmp` 由 `pipeline/make_webmap.py:render_icons()` 用与 `webmap.html`
  同一套 GB 绘图函数渲染, ArcMap 侧用 `PictureMarkerSymbol` 加载 →
  形状与网页完全一致。**不要**在 ArcMap 里另配一套符号。
- 图例别用 ArcMap 的 `LegendElement`(删不掉、样式失控), 由 `layout_ao.py` 自绘。
- 模板必须选**空白** A1: 自带图例/比例尺的模板在 10.8 里删不掉
  (Legacy `LegendElement` 无 `delete()`, `LocateElements` 不认参数), 会与自绘整饰重叠。

### 验收(改完必查, 别只靠肉眼看图)

```bat
:: 只读体检: 页面 841x594、图框 589x312、比例尺 1:50000、四角经纬度、图层与符号类型
C:\Python27\ArcGIS10.8\python.exe arcgis\check_mxd.py
```

- 像素统计查配色: 陆地米黄应占 20–30%, 若为 0 就是海陆压盖问题复发
- PDF 页面应为 841×594 mm 且字体已嵌入
- `.mxd` 在 ArcMap 里打开时重跑会报 Error 32, 先关闭

## GB 12319-2022 强制规则(改图前必读)

1. **深度基准面 = 理论最低潮面**; **高程基准面 = 1985国家高程基准** —— 必须在标题栏声明
2. **水深注记**: 实测斜体; 不可靠/旧资料直体; 特殊水深前加点; 干出高度数字下加横线
3. **礁石**: 明礁/干出礁/适淹礁/暗礁/已知深度暗礁 分类表示; 可能危害航行的不依比例礁石/沉船**必须加绘危险线**(点线圈)
4. **灯质注记**(紫红): 节奏+颜色+周期s 灯高m 射程M, 如 `闪(2)10s 87m 18M`; 白色不注"白"
5. **底质**: 形容词+种类缩写(soM 软泥、cS 粗沙), 双层 `S/M`; 混合 `MS`
6. **助航标志**按 GB 4696(中国海区水上助航标志, IALA-A): 左侧标红罐、右侧标绿锥
7. **图廓整饰**: 图名/图号/比例尺/投影/基准面/单位/图幅/出版说明/罗经花(真北+磁北)/图例
8. 2022 版新增要素: 风力发电场、AIS虚拟航标、VTS报告线、未测量区、应急沉船示位标等

## 关键配置(pipeline/config.py)

- `BBOX` 图幅范围; `CHART` 图名/图号/比例尺/基准面/安全等深线深度
- `STYLE` 分层设色与线画标准; `BOTTOM_TYPES` 底质词表
- `DATA_SOURCES` 数据源与许可证(必须在图面/文档注明)

## 图片/字体/视觉质检约定

- **读图是质检手段, 不是流程必需**: 出图后读取 output/*.png 检查中文渲染、
  注记压盖、符号缺失、图廓要素, 推荐做但可跳过; 网页图用无头浏览器截图复查。
  不要在无关环节反复读图(耗时)。
- **图片是可再生产物**: 仓库只保留一张样例图(output/海图_GB12319_演示图.png)
  与 webmap.html 供直接下载, 其余产物运行即生成, 不必提交仓库。
- **中文字体已内置**(assets/fonts/, GB2312 子集): 克隆即用, 中文注记不会变方块,
  不需要手动下载字体; 生僻字可放完整字体到 .fonts/ 或设 CHART_FONT 环境变量。

## 碍航物铁律(明礁/干出礁/适淹礁/暗礁/沉船)

这几类是海图最容易"流程跑通、图上全空"的地方。**不要凭一次查询结果就说
"本海区没有礁石"** —— 按四通道阶梯逐级确认, 并把结果写进覆盖台账:

```
import(实测/《改正通告》/ENC) > public(OSM 四路查询+名称线索) > coastline(岸线小礁屿) > schematic(位置示意)
```

```bash
python -c "import sys;sys.path.insert(0,'pipeline');import fetch_public_data as f;f.fetch_hazards(True)"  # Q1~Q4
python pipeline/import_hazards.py --src 图幅.000     # 有 ENC 就导入, 优先级最高
python pipeline/import_hazards.py --list-types       # CSV/GeoJSON 写法
```

- 七类**缺一不可**(G11 缺类即 FAIL); 某类真没有实测数据时, 按本图幅真实岸线
  几何补一个"位置示意"点, 并在图廓与报告强制披露; 出版级设
  `hazard_schematic_fill: false`, 缺类就 FAIL, 倒逼补实测。
- 名称线索有黑名单: 客栈/大桥/码头/公司 等含"礁"字的民用设施一律不认;
  `place=island` 且名带"礁"→明礁, 名带"水底/水下/暗"→暗礁(保守)。
- 礁群相距 <60m 合并为一个符号(1:25000 图面 1mm=25m), 跨通道 40m 内去重,
  实测覆盖 OSM。
- 每次出图都写 `data/hazard_coverage.json`: 每类多少、多少真实/示意、哪条通道失败。

## 质量门(quality gates)

- FAIL 清零才可出版; WARN 须人工复核(报告: `output/质检报告.html`)
- 规范类 G1~G15: 基准面声明、图廓完整性、水深落陆、注记重叠、灯质语法、底质词表、
  干出高度、安全等深线、版权标注、演示要素披露、精度 vs 比例尺
- 碍航物门: G11 表示完整性(七类缺一即 FAIL / 危险线 / 干出高度 / 落陆核对)、
  G21 获取通道与披露(哪条查询失败、示意占比、缺类)
- 回归类 G16~G20(`pipeline/gates_regression.py`, 拦已踩过的坑):
  G16 岸线拓扑与海陆互补 / G17 图例与要素一致性 / G18 图名图号一致性 /
  G19 成图海陆配色分布 / G20 交付包数据源连通
- `qa_check.py --strict` 有 FAIL 时退出码 2, `run_all.py` 会据此中止;
  `--delivery <目录>` 可对打包后的交付文件夹单独复检
- **交付不要手工复制**: `package_delivery.py --dest` 固定"mxd 与 shp 同级"的目录结构,
  打完包自动 MD5 + G20 自检; 旧包断链用 `arcgis/repair_mxd.py` 重连


## 合规红线

- 正式航海出版物须有测绘资质; 本工作流输出标注"演示/不得用于航海"
- 中国海图数据涉密管理(公开数据 GEBCO/OSM 可用; 实测海道测量数据受管制)
- 图面必须注明数据来源与许可证(GEBCO / ©OpenStreetMap ODbL / OpenSeaMap)

## 扩展点

- ArcGIS 联动: 阶段⑥产数据包, 阶段⑦调本地 ArcMap 跑四阶段(`arcgis/`, arcpy 2.7 +
  ArcObjects); Pro 用户用 `arcgis/make_chart_pro.py`(arcpy.mp)。详见 docs/06 与
  `arcgis/README_ArcMap本地出图.md`
- 换比例尺: 改 `chart_frame.py` 的 `SCALE` 与图面尺寸, 四阶段自动跟随(图廓整饰也读同一份)
- 自定符号: 改 `pipeline/gb12319.py` 的绘图函数 → 静态图、网页、ArcMap 同步生效
- 真实测量数据: 在 `fetch_public_data.py` 加加载器, 输出同样的 features.json 结构
- 航保通告自动解析: 用 LLM 把《改正通告》文本解析成 DEMO_FEATURES 同构 JSON
- ENC 输出: `export_geojson.py` 属性已按 GB 分类编码, 可续接 S-57/S-101 转换
- 批量图幅: 复制 config.py 为 config_<图号>.py, 循环调用 run_all
