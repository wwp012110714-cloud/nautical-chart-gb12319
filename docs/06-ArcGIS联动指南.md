# 06 · ArcGIS 联动指南（智能制图 × ArcMap 生产）

> 双引擎架构：**AI 智能制图管"数据与决策"，ArcMap 管"成图与生产"**。
> 本文针对 **ArcGIS Desktop（ArcMap 10.x）**——如果你用的是 ArcGIS Pro，
> 见文末附录（脚本不同：ArcMap 用 arcpy.mapping，Pro 用 arcpy.mp）。

## 1. 双引擎分工

```
┌─────────── AI 智能制图层(本工作流 pipeline/) ───────────┐
│ ① 公开数据获取 → ② 要素建模 → ③ GB12319 渲染 → ④ 质检   │
│        ↓ ⑦ arcgis_bridge.py —— 生成 ArcGIS 数据包       │
│   shp/ (ArcMap 主输入) + 海图数据.gpkg + symbols/(符号)   │
│   ★制图建议.json(图层顺序/符号映射/标注规则/质检摘要)    │
└──────────────────────────┬──────────────────────────────┘
                           ↓
┌─────────── ArcMap 生产层(arcgis/) ──────────────────────┐
│ make_chart_arcmap.py  ArcMap 内一键: 加载→符号化→标注→   │
│                       标题栏填充→导出 PDF/TIFF/mxd       │
│ publish_agol.py       REST 发布: 托管图层 + Web 地图      │
└──────────────────────────────────────────────────────────┘
```

**为什么这样分工？** GB 12319 的图式规则、质检、制图决策（取舍/标注优先级）是
"知识密集型"→ AI 擅长；图廓排版、印刷输出、样式资产是"生产工具型"→ ArcMap 是
你手上的行业工具。二者靠 **制图建议.json** 解耦：改图不动脚本，改决策书即可。

> ⚠ ArcMap 读不了 GeoPackage（那是 Pro/QGIS 的格式）——**ArcMap 用 `shp/`**，
> 数据包里同时给了 gpkg 是为了兼容 Pro/QGIS。

## 2. 全自动模式（ArcGIS 成图已内嵌为工作流阶段⑧）

`run_all.py` 现在是**八阶段流水线**，ArcGIS 智能制图是其中一环：

```
① 公开数据 → ② 要素建模 → ③ GB12319渲染 → ④ 质检 → ⑤ GeoJSON
→ ⑥ ArcGIS数据包 → ⑦ ArcGIS智能制图(自动调度 ArcMap/Pro)
→ ⑧ 动态海图(基于 ArcMap 成图)
```

```bash
.venv/bin/python pipeline/run_all.py      # 一键跑到底(含 ArcGIS 成图)
```

阶段⑦的自动化逻辑（`pipeline/arcgis_render.py`）：
1. **发现 ArcGIS 环境**：ArcGIS Desktop 的 Python（如 `C:\Python27\ArcGIS10.8\python.exe`，
   可用 `config.ARCGIS` 或环境变量 `ARCGIS_PYTHON` 指定）→ 优先；找不到则试 Pro 的 Python
2. **后台调用 arcpy 成图**：数据包 + 制图决策书 → 符号化/标注/图廓 → PDF/TIFF/mxd
3. **优雅降级**：无 ArcGIS 的机器自动跳过（exit 2），其余产出不受影响；
   缺图廓模板时给出一次性制作指引后跳过

自动化需要的两个"一次性配置"（10 分钟，之后永久自动）：
| 一次性配置 | 为什么 | 做法 |
|---|---|---|
| 图廓模板 MXD | ArcMap 的 arcpy 不能凭空创建版式元素 | `config.ARCGIS.template_mxd` 指向按 §5 制作的模板 |
| 符号 .lyr 模板 | arcpy 不能凭空创建图片符号 | §3：配好符号另存 `output/arcgis/lyr/` |

> 只想单独跑这一阶段：`python pipeline/arcgis_render.py`。
> 只想手动在 ArcGIS 里点：用工具箱（§2b）。

### 常见疑问：全自动是"调用本地 ArcMap"吗？

**是，分两层：**
1. **后台引擎**（真正干活的）：阶段⑧自动找到你本地 ArcGIS Desktop 的
   Python（含注册表探测），直接调用 **ArcMap 的 arcpy** 完成符号化/标注/
   整饰/导出——不需要你打开 ArcMap 界面，命令行一跑到底
2. **自动打开界面**（看结果的）：成图成功后自动用本地 ArcMap 打开
   `海图工程.mxd` 展示成品（`config.ARCGIS.open_after_done` 可关）

找不到你的 ArcGIS？按优先级探测：`config.ARCGIS.desktop_python` 配置 →
环境变量 `ARCGIS_PYTHON` → 注册表(ESRI/PythonCore) → 常见安装路径。
都不是 → 看阶段⑧输出的提示，把 `python.exe` 路径填进配置即可。

## 2b. 工具箱方式（在 ArcGIS 里手动双击）

**制图本身就发生在 ArcGIS 里**——工作流只负责"喂数据和决策"，出图由 ArcMap 完成。

### 安装工具箱（一次）
1. 把整个项目文件夹拷到装有 ArcMap 的电脑（保持目录结构）
2. ArcMap → **ArcToolbox 窗口 → 右键 → 添加工具箱** → 选择
   `arcgis/GB12319智能制图.pyt`
3. 工具箱出现两个工具：

### ① 一键智能制图（日常用这个）
双击 → 填参数 → 确定，**全程在 ArcGIS 内**完成：
```
[可选]数据流水线(公开数据→建模→质检→制图决策书)
   ↓
ArcMap 内: 按决策书加载图层 → 套用 GB12319 符号(.lyr 模板) →
标注(水深斜体/危险物红/灯质紫红) → 标题栏填充 → 导出 PDF/TIFF/mxd
```
参数说明：
| 参数 | 说明 |
|---|---|
| 工作区 | 项目根目录（含 `pipeline/` 与 `output/`） |
| 先运行数据流水线 | 首次使用/换了图幅时勾选；会用 Python 3 跑 `run_all.py` |
| 图廓模板 MXD | 可选，含 `{{占位符}}` 的整饰模板（见 §5） |
| 导出 PDF / TIFF | 默认都出，300dpi |

### ② 数据准备（只更新数据不出图）
换图幅、更新公开数据、重跑质检时用。同样的工作流七阶段，产出数据包与决策书。

### 备用方式：Python 窗口直跑
不装工具箱也行，ArcMap → 窗口 → Python：
```python
execfile(r"D:\你的路径\nautical-chart-gb12319\arcgis\make_chart_arcmap.py")
```

### 数据包内容（工具箱自动生成/更新）
| 文件 | 说明 |
|---|---|
| `shp/*.shp` | **ArcMap 主输入**：9 个图层（水深/岸线/等深线/碍航物/航标/设施/注记） |
| `海图数据.gdb / .gpkg` | FileGDB（ArcMap 可直接加）/ GeoPackage（Pro/QGIS） |
| `symbols/*.png` | 16 枚 GB 12319 符号图元（与网页海图同一套） |
| `罗经花.png` | 图廓整饰元素 |
| `lyr/` | 符号模板目录（见 §3） |
| `制图建议.json` | ★ 智能制图决策书（见 §4） |

### 可选：发布 ArcGIS Online
```bash
python arcgis/publish_agol.py     # 先在脚本头部填账号/门户
```

## 2c. 动态海图基于 ArcMap 成图（阶段⑧）

阶段⑧的动态海图**以 ArcMap 导出的图面为底图**：图面（陆地/等深线/标注/制图综合）
是 ArcGIS 的专业水准，动态层叠在上面保持"活"的：

```
ArcMap 出图时额外导出 ArcMap底图.png
  (数据框范围精确对齐图幅; 隐藏水深/碍航物/航标等动态要素层)
        ↓
阶段⑧ make_webmap.py 检测到 ArcMap底图.png
  -> 底图模式: ArcMap 影像铺底 + 动态要素矢量叠加
     (灯质闪烁标记 / 潮汐安全水深分析(水深标红) / 悬停查询)
  -> 没有 ArcMap底图.png 时自动回退"矢量模式"(不依赖 ArcGIS 的独立形态)
```

为什么动态要素不画进底图？灯质要**闪烁**、水深要随**潮汐**变色——这些必须是动态层。
底图负责"专业图面"，动态层负责"航海交互"，各司其职。
标题栏会自动标注 `底图 ArcMap 成图(动态要素为矢量叠加)`。

## 3. 符号问题（ArcMap 的现实约束，10 分钟一次性配置）

ArcMap 的 arcpy **无法凭空创建图片符号**（Pro 的 CIM 可以，ArcMap 不行）。
推荐"配一次，永逸"：

1. 运行脚本加载图层后，在 ArcMap 里打开某图层的 符号系统 → 符号选择器 →
   编辑符号 → 类型选 **图片标记符号** → 选 `symbols/` 对应的 PNG
   （碍航物按字段 `gb_type` 分类配：rock_* / wreck_* / lighthouse / buoy_*）
2. 右键图层 → **另存为图层文件**，与 shp 图层同名（如 `hazards.lyr`）存进 `output/arcgis/lyr/`
3. 以后每次运行脚本都会 `UpdateLayer` 自动套用这些模板

不配模板也能跑：脚本会设置图层顺序/标注/标题栏，符号用 ArcMap 默认渲染，之后手调。

## 4. 制图建议.json —— 智能制图的"决策书"

工作流的智能化不在"画得像"，而在**替你做制图决策**：

| 字段 | 内容 | 例 |
|---|---|---|
| `scale_advice` | 依比例尺的取舍决策 | "1:50 000 港湾图：障碍物/航标全保留（安全优先）；水深点图上 9.6mm 达详查密度；岸线不化简" |
| `layers[].draw_order` | 图层压盖顺序 | 岸线 2 → 等深线 3 → 水深 4 → 碍航物 5 → 航标 6 |
| `layers[].symbol` | 符号映射 | 按 `gb_type` 映射到 `symbols/` 图元；安全等深线加粗蓝色 |
| `label_rules` | GB 12319 注记规则 | 实测斜体/干出下划线/灯质紫红/冲突优先级"危险物>航标>水深" |
| `qa_summary / qa_warns` | 质检结论带入生产 | 14 PASS / 1 WARN（GEBCO 精度警示） |
| `compliance` | 合规声明 | 演示用途/数据署名/坐标系 |

> 换图幅/改安全水深/调标注：改 `pipeline/config.py` 重跑全流程，
> 数据包和决策书自动更新，ArcMap 脚本不用动。

## 5. 图廓整饰模板（推荐做一次）

ArcMap 的 arcpy 不能新建版式元素，但能**填充已有元素**。做一个模板 mxd：

1. A3 横版式，画好内图廓/标题栏框架
2. 添加文本元素，内容写占位符：`{{TITLE}}` `{{CHART_NO}}` `{{SCALE}}`
   `{{SOUNDING_DATUM}}` `{{HEIGHT_DATUM}}` `{{SOURCES}}` `{{NOTICE}}`
3. 加入图例、比例尺条、图片元素（命名含"罗经"，指向 `symbols/罗经花.png`）
4. 保存为 `arcgis/海图模板.mxd`，并在脚本头部 `TEMPLATE_MXD` 填它的路径

运行脚本时占位符自动替换为实际值，罗经花图片自动指向最新 PNG。

## 6. 常见问题

| 问题 | 处理 |
|---|---|
| Python 报编码错误 | ArcMap 是 Python 2.7；脚本已双版本兼容，勿改文件编码（UTF-8） |
| `execfile` 不存在 | 那是 Pro/新版 Python；ArcMap 10.x 用 `execfile`，Pro 用 `exec(open(...).read())` |
| 找不到 shp 图层 | 确认整个 `output/arcgis/` 都拷贝了；图层名与决策书 `gpkg_layer` 一致 |
| 符号是默认的 | 见 §3，配一次 .lyr 模板；或在符号选择器里手调 |
| 标注不显示 | 图层属性 → 标注 勾选；脚本已设 `showLabels`，个别数据框需重启标注 |
| 想加自己的字体/颜色 | 修改脚本顶部 `LABEL_STYLE` 或决策书 `label_rules` |
| 没有 ArcMap | 阶段③静态图/阶段⑥动态海图不依赖 ArcGIS；ArcGIS 是"专业生产增强" |

## 7. 合规提醒（发布/共享前必读）

1. 本产品为**演示用途，不得用于航海**；正式航海图出版须测绘资质 + 实测数据
2. 公开数据衍生品须保留署名：GEBCO 2020 / ©OpenStreetMap (ODbL) / OpenSeaMap
3. 发布到公网前自查无涉密要素——本演示数据已核查

## 附录：ArcGIS Pro 版（备用）

若日后升级 Pro：用 `arcgis/make_chart_pro.py`（arcpy.mp + CIM 符号，可编程创建
图片符号和版式，无需 .lyr 模板），数据包里的 `海图数据.gpkg` 直接喂给它。
在 Pro 的 Python 窗口执行：
```python
exec(open(r'D:\你的路径\nautical-chart-gb12319\arcgis\make_chart_pro.py',
          encoding='utf-8').read())
```

## 8. 进阶路线

- **P1**：把模板 mxd 做成团队资产（.mxd + .lyr 打包复用）
- **P2**：ArcToolbox 脚本工具(.tbx)封装三步为向导
- **P3**：改正通告解析 → 图层增量更新 → 一键重出图（现势性闭环）
