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
| ④ 质检 | `qa_check.py` | features.json + config | `qa_report.json` + 质检报告.html | 15 项检查, FAIL 清零 |
| ⑤ 数据导出 | `export_geojson.py` | features.json | chart_features/soundings.geojson | 坐标/属性完整性 |
| ⑥ ArcGIS 数据包 | `arcgis_bridge.py` | features.json + qa_report | shp/gpkg/符号PNG + 制图建议.json(智能制图决策书) | 几何类型分层校验 |
| ⑦ ArcGIS 智能制图 | `arcgis_render.py` | 数据包+决策书 | PDF/TIFF/mxd + ArcMap底图.png(自动调用本地 ArcMap; 无环境跳过) | 优雅降级 |
| ⑧ 动态海图 | `make_webmap.py` | features.json + ArcMap底图.png | webmap.html(基于 ArcMap 成图的动态海图; 无底图回退矢量模式) | 无头浏览器截图验证 |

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

## 质量门(quality gates)

- FAIL 清零才可出版; WARN 须人工复核(报告: `output/质检报告.html`)
- 固定检查: 基准面声明、图廓完整性、水深落陆、注记重叠、灯质语法、底质词表、
  干出高度、危险线配置、安全等深线、版权标注、演示要素披露、精度 vs 比例尺

## 合规红线

- 正式航海出版物须有测绘资质; 本工作流输出标注"演示/不得用于航海"
- 中国海图数据涉密管理(公开数据 GEBCO/OSM 可用; 实测海道测量数据受管制)
- 图面必须注明数据来源与许可证(GEBCO / ©OpenStreetMap ODbL / OpenSeaMap)

## 扩展点

- ArcGIS 联动: 阶段⑦产出数据包; ArcMap 用 `arcgis/make_chart_arcmap.py`(arcpy.mapping,
  Python 2.7)一键成图, Pro 用 `make_chart_pro.py`(arcpy.mp); 详见 docs/06
- 真实测量数据: 在 `fetch_public_data.py` 加加载器, 输出同样的 features.json 结构
- 航保通告自动解析: 用 LLM 把《改正通告》文本解析成 DEMO_FEATURES 同构 JSON
- ENC 输出: `export_geojson.py` 属性已按 GB 分类编码, 可续接 S-57/S-101 转换
- 批量图幅: 复制 config.py 为 config_<图号>.py, 循环调用 run_all
