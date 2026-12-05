# -*- coding: utf-8 -*-
"""
ArcMap 一键成图脚本 (arcpy.mapping, ArcGIS Desktop 10.x)
=======================================================
智能制图工作流的 ArcMap 生产端。读取 output/arcgis/ 数据包
(shp/ + symbols/ + 制图建议.json), 在 ArcMap 中完成:
加载图层 -> 符号化(.lyr 模板或基础渲染) -> 标注(GB12319 注记规则) ->
标题栏填充 -> 导出 PDF/TIFF。

【运行环境】ArcGIS Desktop 10.x (ArcMap), 自带 Python 2.7
【运行方式】ArcMap 打开地图文档(或新建空白地图)后, 窗口 → Python:

    execfile(r"D:\你的路径\nautical-chart-gb12319\arcgis\make_chart_arcmap.py")

  (ArcMap 的 Python 2.7 用 execfile; 也可在 ArcToolbox 添加脚本工具)

【兼容性】本脚本同时兼容 Python 2.7(ArcMap) 与 Python 3(便于检查语法)。

【关于符号】ArcMap 的 arcpy 无法凭空创建图片符号。两种方式:
  A. 一次性手工配好(推荐, 10 分钟): 在符号选择器里把 symbols/ 的 PNG 设为
     图片符号, 然后右键图层 -> 另存为图层文件 到 output/arcgis/lyr/,
     以后本脚本会自动用 UpdateLayer 复用(见 docs/06 §3);
  B. 直接跑本脚本: 自动设置标注/图层顺序/标题栏, 符号用基础渲染, 之后手调。
"""
from __future__ import print_function

import io
import json
import os

import arcpy
import arcpy.mapping as mapping

# ============================================================ 配置区
ROOT = r""          # 工作区根目录(含 output/ 的目录); 留空则自动取本脚本上两级
EXPORT_PDF = True
EXPORT_TIFF = True
TEMPLATE_MXD = r""  # 可选: 图廓整饰模板 MXD 路径(docs/06 §2 教你做一次)
# ============================================================

if not ROOT:
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(ROOT, "output", "arcgis")
SHP = os.path.join(PKG, "shp")
SYM = os.path.join(PKG, "symbols")
LYR_DIR = os.path.join(PKG, "lyr")

_advice_path = os.path.join(PKG, u"制图建议.json")
ADVICE = json.load(io.open(_advice_path, encoding="utf-8"))
CH = ADVICE["chart"]

# GB 12319 标注样式(注记规则来自制图建议)
LABEL_STYLE = {
    "soundings": {"color": (20, 48, 74), "italic": True, "size": 7.5},
    "hazards":   {"color": (176, 0, 0), "italic": False, "size": 7},
    "aids":      {"color": (138, 0, 112), "italic": False, "size": 7},
    "notes":     {"color": (26, 26, 26), "italic": False, "size": 6.5},
    "contours":  {"color": (0, 80, 160), "italic": False, "size": 7},
}


def log(msg):
    print(u"[arcmap] " + msg)


def find_shp(layer_name):
    p = os.path.join(SHP, layer_name + ".shp")
    return p if os.path.exists(p) else None


def add_layers(mxd, df):
    """按制图建议的压盖顺序加载 shp 图层(先加的在下)。"""
    cfgs = sorted(ADVICE["layers"], key=lambda x: x.get("draw_order", 99))
    added = {}
    for cfg in cfgs:
        name = cfg.get("gpkg_layer")
        if not name:
            continue
        shp = find_shp(name)
        if not shp:
            log(u"跳过(缺文件): " + name)
            continue
        try:
            lyr = mapping.Layer(shp)
            mapping.AddLayer(df, lyr, "AUTO_ARRANGE")
            real = [l for l in mapping.ListLayers(mxd) if l.name == name]
            if real:
                added[name] = (real[0], cfg)
                log(u"加载 " + cfg["name"] + u" -> " + name)
        except Exception as e:
            log(u"加载失败 " + name + u": " + str(e))
    return added


def apply_lyr_template(mxd, df, name, lyr, cfg):
    """方式A: 若用户保存过 .lyr 符号模板, 直接套用(推荐)。"""
    lp = os.path.join(LYR_DIR, name + ".lyr")
    if not os.path.exists(lp):
        return False
    try:
        src = mapping.Layer(lp)
        mapping.UpdateLayer(df, lyr, src, True)
        log(u"套用符号模板 " + lp)
        return True
    except Exception as e:
        log(u"模板套用失败(改用基础渲染): " + str(e))
        return False


def apply_basic_symbology(lyr, cfg):
    """方式B: arcpy 能做的基础渲染(精细符号需 .lyr 模板)。"""
    sym = cfg.get("symbol", {})
    stype = sym.get("type")
    try:
        if stype == "unique_values":
            lyr.symbology.updateRenderer("UNIQUE_VALUES")
            lyr.symbology.valueField = sym["field"]
            lyr.symbology.addAllValues()
        elif stype == "point_no_symbol":
            lyr.visible = False if cfg["name"].startswith(u"点状") else lyr.visible
        # single_line/single_fill: ArcMap 默认线面符号, 可 .lyr 模板精调
    except Exception as e:
        log(u"基础渲染失败(可忽略, 用模板精调): " + str(e))


def apply_labels(lyr, cfg):
    """GB 12319 标注: 表达式 + 字体样式(斜体/颜色)。"""
    lab = cfg.get("label")
    if not lab:
        return
    try:
        lc = lyr.labelClasses[0]
        field = lab["field"]
        lc.expression = u"[" + field + u"]"
        try:
            lc.expressionLanguage = "VBSCRIPT"
        except Exception:
            pass
        style = LABEL_STYLE.get(cfg.get("gpkg_layer", ""), {})
        color = lab.get("color", style.get("color", (20, 48, 74)))
        lc.symbol.color.rgb = arcpy.Color(*color)
        lc.symbol.font.size = lab.get("size_pt", style.get("size", 7))
        lc.symbol.font.name = u"Microsoft YaHei"
        lc.symbol.font.italic = (lab.get("font_style") == "italic"
                                 or style.get("italic", False))
        lc.symbol.haloSymbol.color.rgb = arcpy.Color(255, 255, 255)
        lc.symbol.haloSize = 0.7
        lyr.showLabels = True
        log(u"标注 " + cfg["name"] + u" (" + field + u")")
    except Exception as e:
        log(u"标注设置失败: " + str(e))


def fill_title_block(mxd):
    """标题栏文本填充: 模板 MXD 中的 {{占位符}} 被替换为实际值。
    模板制作见 docs/06 §2; 无模板时自动跳过。"""
    pairs = {
        u"{{TITLE}}": CH["title"],
        u"{{CHART_NO}}": CH["chart_no"],
        u"{{SCALE}}": CH["scale"],
        u"{{PROJECTION}}": CH["projection"],
        u"{{SOUNDING_DATUM}}": u"深度基准面 " + CH["sounding_datum"],
        u"{{HEIGHT_DATUM}}": u"高程基准面 " + CH["height_datum"],
        u"{{SOURCES}}": u"资料: GEBCO 2020 / (c)OpenStreetMap(ODbL) / OpenSeaMap",
        u"{{NOTICE}}": u"演示产品, 不得用于航海",
    }
    hit = 0
    for old, new in pairs.items():
        try:
            mapping.FindAndReplaceTextElements(mxd, "TEXT_ELEMENT", old, new)
            hit += 1
        except Exception:
            pass
    if hit:
        log(u"标题栏填充 " + str(hit) + u" 项")
    else:
        log(u"未发现 {{占位符}}(未用模板或已填充), 跳过")


def replace_compass(mxd):
    """模板中的罗经花图片替换成 symbols/罗经花.png(若模板含名为罗经花的图片元素)。"""
    try:
        for el in mapping.ListLayoutElements(mxd, "PICTURE_ELEMENT"):
            if u"罗经" in el.name:
                el.sourceImage = os.path.join(SYM, u"罗经花.png")
                log(u"罗经花图片已更新")
    except Exception as e:
        log(u"罗经花替换跳过: " + str(e))


def main():
    log(u"工作区: " + ROOT)
    if TEMPLATE_MXD and os.path.exists(TEMPLATE_MXD):
        mxd = mapping.MapDocument(TEMPLATE_MXD)
        log(u"使用图廓模板: " + TEMPLATE_MXD)
    else:
        mxd = mapping.MapDocument("CURRENT")
        log(u"使用当前打开的地图文档(CURRENT)")
    dfs = mapping.ListDataFrames(mxd)
    if not dfs:
        raise RuntimeError(u"地图文档中没有数据框, 请先在 ArcMap 打开/新建地图")
    df = dfs[0]
    df.name = u"海图"

    log(u"[1/4] 加载图层 ...")
    added = add_layers(mxd, df)

    log(u"[2/4] 符号化 + 标注 ...")
    for name, (lyr, cfg) in added.items():
        if not apply_lyr_template(mxd, df, name, lyr, cfg):
            apply_basic_symbology(lyr, cfg)
        apply_labels(lyr, cfg)

    log(u"[3/4] 图廓整饰 ...")
    fill_title_block(mxd)
    replace_compass(mxd)

    log(u"[4/4] 导出 ...")
    out_pdf = os.path.join(PKG, u"ArcMap成品图.pdf")
    out_tif = os.path.join(PKG, u"ArcMap成品图.tif")
    if EXPORT_PDF:
        mapping.ExportToPDF(mxd, out_pdf, resolution=300)
        log(u"PDF -> " + out_pdf)
    if EXPORT_TIFF:
        mapping.ExportToTIFF(mxd, out_tif, resolution=300)
        log(u"TIFF -> " + out_tif)
    try:
        mxd.saveACopy(os.path.join(PKG, u"海图工程.mxd"))
        log(u"工程已保存 海图工程.mxd")
    except Exception as e:
        log(u"工程保存跳过(用的是 CURRENT 文档): " + str(e))
    log(u"完成。")


if __name__ == "__main__":
    main()
