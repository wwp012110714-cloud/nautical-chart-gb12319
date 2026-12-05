# -*- coding: utf-8 -*-
"""
ArcMap 智能制图核心 (arcpy.mapping, ArcGIS Desktop 10.x)
========================================================
把智能制图工作流的数据包(output/arcgis/)直接在 ArcMap 里变成专业海图:
加载图层 -> 符号化(.lyr 模板或基础渲染) -> GB12319 标注 -> 标题栏填充 -> 导出。

三种用法:
  A. ArcToolbox 双击 "GB12319智能制图.pyt" 里的工具(推荐, 全程在 ArcGIS 内);
  B. ArcMap 的 Python 窗口: execfile(r"...\arcgis\make_chart_arcmap.py");
  C. 其他脚本调用: from make_chart_arcmap import run; run(root=r"D:\...")

兼容 Python 2.7(ArcMap) 与 Python 3(语法检查用)。
符号说明: ArcMap 的 arcpy 无法凭空创建图片符号, 首次请按 docs/06 §3
把 symbols/ 的 PNG 配成图片符号并另存 .lyr 到 output/arcgis/lyr/, 之后自动套用。
"""
from __future__ import print_function

import io
import json
import os
import sys

import arcpy
import arcpy.mapping as mapping

# 默认配置(可被 run() 覆盖)
ROOT = r""          # 工作区根目录(含 output/); 留空取本脚本上两级
TEMPLATE_MXD = r""  # 可选: 图廓整饰模板 MXD(docs/06 §5)
EXPORT_PDF = True
EXPORT_TIFF = True

PKG = SHP = SYM = LYR_DIR = None
ADVICE = None
CH = None

# GB 12319 标注样式(注记规则)
LABEL_STYLE = {
    "soundings": {"color": (20, 48, 74), "italic": True, "size": 7.5},
    "hazards":   {"color": (176, 0, 0), "italic": False, "size": 7},
    "aids":      {"color": (138, 0, 112), "italic": False, "size": 7},
    "notes":     {"color": (26, 26, 26), "italic": False, "size": 6.5},
    "contours":  {"color": (0, 80, 160), "italic": False, "size": 7},
}


def log(msg):
    try:
        arcpy.AddMessage(u"[智能制图] " + msg)
    except Exception:
        print(u"[智能制图] " + msg)


def load(root=None):
    """初始化工作区与决策书。"""
    global ROOT, PKG, SHP, SYM, LYR_DIR, ADVICE, CH
    if root:
        ROOT = root
    if not ROOT:
        ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    PKG = os.path.join(ROOT, "output", "arcgis")
    SHP = os.path.join(PKG, "shp")
    SYM = os.path.join(PKG, "symbols")
    LYR_DIR = os.path.join(PKG, "lyr")
    ap = os.path.join(PKG, u"制图建议.json")
    if not os.path.exists(ap):
        raise RuntimeError(
            u"未找到数据包 " + ap + u"; 请先运行 pipeline/arcgis_bridge.py "
            u"(或用工具箱的『数据准备』工具)")
    ADVICE = json.load(io.open(ap, encoding="utf-8"))
    CH = ADVICE["chart"]
    log(u"工作区: " + ROOT)
    return ADVICE


def find_shp(layer_name):
    p = os.path.join(SHP, layer_name + ".shp")
    return p if os.path.exists(p) else None


def add_layers(mxd, df):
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


def apply_lyr_template(mxd, df, name, lyr):
    lp = os.path.join(LYR_DIR, name + ".lyr")
    if not os.path.exists(lp):
        return False
    try:
        src = mapping.Layer(lp)
        mapping.UpdateLayer(df, lyr, src, True)
        log(u"套用符号模板 " + name + u".lyr")
        return True
    except Exception as e:
        log(u"模板套用失败(改用基础渲染): " + str(e))
        return False


def apply_basic_symbology(lyr, cfg):
    sym = cfg.get("symbol", {})
    stype = sym.get("type")
    try:
        if stype == "unique_values":
            lyr.symbology.updateRenderer("UNIQUE_VALUES")
            lyr.symbology.valueField = sym["field"]
            lyr.symbology.addAllValues()
    except Exception as e:
        log(u"基础渲染提示(可用 .lyr 模板精调): " + str(e))


def apply_labels(lyr, cfg):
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
        try:
            lc.symbol.haloSymbol.color.rgb = arcpy.Color(255, 255, 255)
            lc.symbol.haloSize = 0.7
        except Exception:
            pass
        lyr.showLabels = True
        log(u"标注 " + cfg["name"] + u" (" + field + u")")
    except Exception as e:
        log(u"标注设置失败: " + str(e))


def fill_title_block(mxd):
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
    log(u"标题栏填充 " + str(hit) + u" 项" if hit else
        u"未发现 {{占位符}}(未用模板或已填充)")


def replace_compass(mxd):
    try:
        for el in mapping.ListLayoutElements(mxd, "PICTURE_ELEMENT"):
            if u"罗经" in el.name:
                el.sourceImage = os.path.join(SYM, u"罗经花.png")
                log(u"罗经花图片已更新")
    except Exception as e:
        log(u"罗经花替换跳过: " + str(e))


def export_base_image(mxd, df, out_png):
    """导出"动态海图底图": 只含地图内容(隐藏动态要素层), 供 webmap 影像叠加。
    动态层(水深/碍航物/航标/注记)由动态海图自己绘制, 以支持灯质闪烁与潮汐分析。"""
    dynamic = (u"soundings", u"hazards", u"aids", u"notes")
    hidden = []
    try:
        for l in mapping.ListLayers(mxd, data_frame=df):
            if l.name in dynamic and l.visible:
                l.visible = False
                hidden.append(l)
        mapping.ExportToPNG(mxd, out_png, data_frame=df, df_export_width=1800)
        try:
            meta = {"bbox": {"lat_min": df.extent.YMin, "lon_min": df.extent.XMin,
                             "lat_max": df.extent.YMax, "lon_max": df.extent.XMax},
                    "chart_no": CH.get("chart_no")}
            import json as _j
            _j.dump(meta, open(out_png + ".meta.json", "w", encoding="utf-8"),
                    ensure_ascii=False)
        except Exception:
            pass
        log(u"动态海图底图 -> " + out_png)
    finally:
        for l in hidden:
            try:
                l.visible = True
            except Exception:
                pass


def run(root=None, template_mxd=None, export_pdf=True, export_tiff=True,
        out_dir=None):
    """智能制图主入口。返回导出的 PDF 路径(未导出则 None)。"""
    global TEMPLATE_MXD, EXPORT_PDF, EXPORT_TIFF
    if template_mxd:
        TEMPLATE_MXD = template_mxd
    EXPORT_PDF, EXPORT_TIFF = export_pdf, export_tiff
    load(root)
    out_dir = out_dir or PKG

    if TEMPLATE_MXD and os.path.exists(TEMPLATE_MXD):
        mxd = mapping.MapDocument(TEMPLATE_MXD)
        log(u"使用图廓模板: " + TEMPLATE_MXD)
    else:
        mxd = mapping.MapDocument("CURRENT")
        log(u"使用当前地图文档(CURRENT)")
    dfs = mapping.ListDataFrames(mxd)
    if not dfs:
        raise RuntimeError(u"地图文档没有数据框, 请先在 ArcMap 打开/新建地图")
    df = dfs[0]
    df.name = u"海图"
    # 数据框对齐图幅范围(保证 ArcMap底图.png 与动态海图坐标精确套合)
    ext = CH.get("extent_wgs84")
    if ext:
        try:
            df.spatialReference = arcpy.SpatialReference(4326)
            df.extent = arcpy.Extent(ext[0], ext[1], ext[2], ext[3])
            log(u"数据框范围: " + u", ".join(str(v) for v in ext))
        except Exception as e:
            log(u"设置数据框范围失败(底图套合可能偏差): " + str(e))

    log(u"[1/4] 加载图层 ...")
    added = add_layers(mxd, df)
    log(u"[2/4] 符号化 + 标注 ...")
    for name, (lyr, cfg) in added.items():
        if not apply_lyr_template(mxd, df, name, lyr):
            apply_basic_symbology(lyr, cfg)
        apply_labels(lyr, cfg)
    log(u"[3/4] 图廓整饰 ...")
    fill_title_block(mxd)
    replace_compass(mxd)

    # 动态海图底图(阶段⑧消费): 纯地图内容, 不含动态要素层
    export_base_image(mxd, df, os.path.join(out_dir, u"ArcMap底图.png"))

    log(u"[4/4] 导出 ...")
    pdf_path = None
    if EXPORT_PDF:
        pdf_path = os.path.join(out_dir, u"ArcMap成品图.pdf")
        mapping.ExportToPDF(mxd, pdf_path, resolution=300)
        log(u"PDF -> " + pdf_path)
    if EXPORT_TIFF:
        mapping.ExportToTIFF(mxd, os.path.join(out_dir, u"ArcMap成品图.tif"),
                             resolution=300)
    try:
        mxd.saveACopy(os.path.join(out_dir, u"海图工程.mxd"))
        log(u"工程已保存 海图工程.mxd")
    except Exception as e:
        log(u"工程保存跳过: " + str(e))
    log(u"完成。")
    return pdf_path


def main():
    """命令行入口(供工作流阶段⑧调度):
    python make_chart_arcmap.py [ROOT] [--template xx.mxd] [--no-pdf] [--no-tif]
    """
    args = sys.argv[1:]
    root, tpl = None, None
    pdf, tif = True, True
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--template" and i + 1 < len(args):
            tpl = args[i + 1]
            i += 2
        elif a == "--no-pdf":
            pdf = False
            i += 1
        elif a == "--no-tif":
            tif = False
            i += 1
        elif not a.startswith("-"):
            root = a
            i += 1
        else:
            i += 1
    run(root=root, template_mxd=tpl, export_pdf=pdf, export_tiff=tif)


if __name__ == "__main__":
    main()
