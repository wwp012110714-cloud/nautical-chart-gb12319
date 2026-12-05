# ArcMap 本地出图（ArcGIS Desktop 10.8）

`output/arcgis/` 下的 `海图工程.mxd`、`ArcMap成品图.pdf / .tif / .png` 由本机
**ArcGIS Desktop 10.8** 真实出图，不是 matplotlib 模拟。

## 环境

| 项 | 值 |
|---|---|
| ArcMap | `D:\ArcGIS\Desktop10.8\bin\ArcMap.exe`（许可 ArcInfo） |
| Python | `C:\Python27\ArcGIS10.8\python.exe`（2.7 / 32 位，带 arcpy 10.8） |
| 图幅模板 | `...\MapTemplates\Standard Page Sizes\ISO (A) Page Sizes\ISO A1 Landscape.mxd`（脚本按 ArcGIS 安装目录自动查找；可用 `ARCGIS_A1_TEMPLATE` 指定） |
| 符号引擎 | ArcObjects（comtypes + `D:\ArcGIS\Desktop10.8\com\*.olb`） |

## 一键重跑（四阶段，顺序不能换）

```bat
set PYTHONPATH=arcgis
C:\Python27\ArcGIS10.8\python.exe arcgis\make_chart_arcmap_arcpy.py
C:\Python27\ArcGIS10.8\python.exe arcgis\apply_symbols_ao.py
C:\Python27\ArcGIS10.8\python.exe arcgis\layout_ao.py
C:\Python27\ArcGIS10.8\python.exe arcgis\finalize_extent.py

:: 出图后体检(只读): 页面/图框/比例尺/四角经纬度/图层与符号类型
C:\Python27\ArcGIS10.8\python.exe arcgis\check_mxd.py
```

> 在流水线里只需 `python pipeline/arcgis_render.py`（四阶段已串好，无 ArcGIS 时 exit 2 跳过）。
> 只要 PDF 不要 TIF：`set CHART_NO_TIF=1`（`CHART_NO_PDF=1` 同理）。

| 阶段 | 做什么 |
|---|---|
| `make_chart_arcmap_arcpy.py` | 套 A1 模板 → 清空版面元素 → 图框 589×312 mm、严格 1:50 000 → 加 10 图层 → 另存 `.mxd` |
| `apply_symbols_ao.py` | ArcObjects 写 GB 12319 符号（填色/线型/图片图标）与注记 |
| `layout_ao.py` | 自绘图廓、图名、资料表、图例、比例尺条、指北针、制图说明 |
| `finalize_extent.py` | **重新钉图框** → 存盘 → 导出 PDF/TIF/PNG（300 dpi） |

> 若 `.mxd` 正在 ArcMap 中打开，先关闭，否则写文件报 Error 32。

## 成图参数

| 项 | 值 |
|---|---|
| 页面 | A1 横 841 × 594 mm（**版面单位是毫米，不是英寸**） |
| 图框 | 589 × 312 mm @ (29, 160)，覆盖 29.45 × 15.60 km |
| 比例尺 | **1:50 000 严格**（由图面尺寸反算地理范围，四角实测 121.4602–121.7698 E / 31.3196–31.4603 N） |
| 投影 | 墨卡托，基准纬线 31°23′N，中央经线 121.615°E |
| 图层 | 10 层：海域、陆地、浅滩/管线保护区、等深线、岸线、航道/海底管线、水深注记、底质注记、碍航物、助航标志 |
| 整饰 | 图名、副题、7 行资料表（图号/比例尺/投影/坐标系/深度基准/高程基准/安全水深）、图例 18 项、比例尺条、指北针、制图说明、警示 |

## 三个必须知道的坑（都已在代码里注释）

1. **版面单位是毫米。** 早先版本把英寸值赋给毫米版面，数据框被压成 23 mm，
   比例尺漂到 1:1 682 580，图面一片空白。现统一走 `arcgis/chart_frame.py`：
   先定 589×312 mm 图面，再按 1:50 000 反算范围。

2. **投影中心要交给 arcpy 算。** 手写 `R·cosφ₀·ln(tan(...))` 与 ArcGIS 的
   椭球墨卡托差 ~9.6 km，会整体偏移。`chart_frame.frame_envelope()` 用
   `projectAs()` 取中心，实测四角与设计范围一致。

3. **ArcObjects 打开再保存，会把数据框重置成全图范围**（比例尺变 1:70 181）。
   所以必须有 `finalize_extent.py` 在最后重新钉一遍图框再导出，否则成品不是 1:50 000。

## 符号与网页一致

`symbols_bmp/*.bmp` 由 `pipeline/make_webmap.py:render_icons()` 用同一套 GB 12319
绘图函数渲染——与 `webmap.html`、静态图的符号是**同一份定义**，所以形状完全一致。
ArcMap 侧用 `PictureMarkerSymbol` 加载这些 BMP（白底 + 白色设为透明色，
10.x 不支持 PNG alpha），并关闭 `ScaleSymbols` 防止 1:50 000 下图标被压小。

## 陆地 / 海域必须互补

`pipeline/arcgis_bridge.py` 现在生成：

- 陆地 = 陆域环 − 内部水域环
- 海域 = 图幅矩形 − 陆地

两者**互不重叠**。早期版本是两个各自独立的整幅面，ArcMap 会把陆地压在海域下面，
图面只剩一片蓝（陆地填充 0 像素），排查花了很久。

## 已知限制

- 浅滩用纯色填充，没有网点/斜线网纹（ArcMap `SimpleFillSymbol` 单一颜色，
  想做网纹需换成 `LineFillSymbol`，会让水色变白，权衡后保持纯色）。
- 水深注记按 GEBCO 网格点标注，密度随网格（~450 m）而定，未做取舍抽稀。
- 底图数据为公开数据派生（GEBCO / OSM / OpenSeaMap），**不得用于航海**。

## 相关文件

- `chart_frame.py` —— 图框几何唯一来源（页面/图面尺寸、投影中心、经纬度反查）
- `make_chart_arcmap_arcpy.py` —— 阶段一（arcpy.mapping；模板自动发现）
- `apply_symbols_ao.py` —— 阶段二（ArcObjects 符号 + 注记）
- `layout_ao.py` —— 阶段三（版面整饰）
- `finalize_extent.py` —— 阶段四（钉图框 + 导出）
- `export_mxd.py` —— 纯导出（被阶段四调用；路径由文件位置推导，支持 `CHART_NO_*` 开关）
- `check_mxd.py` —— 成图体检（只读，比例尺/图框/四角/图层；不符时 exit 1）
- `make_chart_arcmap.py` / `make_chart_pro.py` —— 仓库自带/Pro 版本，本机跑不通，保留参考
