# -*- coding: utf-8 -*-
"""
ArcGIS Pro 智能制图脚本 (arcpy.mp, Pro 3.x) —— 备用路线
========================================================
当机器上是 ArcGIS Pro 而非 ArcMap 时, 工作流阶段⑧自动调度本脚本。
Pro 的 CIM API 可编程创建图片符号(不需要 .lyr 模板), 但布局元素仍需
模板 .aprx 提供(Pro 的 arcpy.mp 不能凭空新建版式)。

运行: python make_chart_pro.py [ROOT] [--template xx.aprx] [--no-pdf] [--no-tif]
或 Pro 的 Python 窗口: exec(open(...,encoding='utf-8').read())
"""
from __future__ import print_function

import json
import os
import sys

import arcpy

ROOT = r""


def log(m):
    try:
        arcpy.AddMessage(u"[智能制图] " + m)
    except Exception:
        print(u"[智能制图] " + m)


def sym_color(rgb):
    return {"type": "CIMRGBColor", "values": [rgb[0], rgb[1], rgb[2], 100]}


def picture_marker(png, mm=3.2):
    return {"type": "CIMPictureMarker", "url": png,
            "size": mm * 2.8346, "anchorPoint": {"x": 0, "y": 0},
            "anchorPointUnits": "Relative"}


def apply_symbology(lyr, cfg, sym_dir):
    sym = cfg.get("symbol", {})
    stype = sym.get("type")
    cim = lyr.getDefinition("V2")
    if stype == "unique_values" and "picture_marker" in sym:
        classes = []
        for cls, png in sym["picture_marker"].items():
            classes.append({"type": "CIMUniqueValueClass", "values": [[cls]],
                            "symbol": {"type": "CIMPointSymbol",
                                       "symbolLayers": [
                                           picture_marker(
                                               os.path.join(sym_dir, png))]},
                            "label": cls})
        cim.renderer = {"type": "CIMUniqueValueRenderer",
                        "fields": [sym["field"]],
                        "groups": [{"type": "CIMUniqueValueGroup",
                                    "classes": classes}]}
    elif stype == "unique_values":
        classes = []
        for cls, style in sym["classes"].items():
            classes.append({"type": "CIMUniqueValueClass", "values": [[cls]],
                            "symbol": {"type": "CIMLineSymbol",
                                       "symbolLayers": [{
                                           "type": "CIMSimpleLineSymbol",
                                           "color": sym_color(style["color"]),
                                           "width": style.get("width_pt", .7)}]},
                            "label": cls})
        cim.renderer = {"type": "CIMUniqueValueRenderer",
                        "fields": [sym["field"]],
                        "groups": [{"type": "CIMUniqueValueGroup",
                                    "classes": classes}]}
    elif stype == "single_line":
        cim.renderer = {"type": "CIMSimpleRenderer",
                        "symbol": {"type": "CIMLineSymbol",
                                   "symbolLayers": [{
                                       "type": "CIMSimpleLineSymbol",
                                       "color": sym_color(sym["color"]),
                                       "width": sym.get("width_pt", 1.0)}]}}
    lyr.setDefinition(cim)


def apply_labels(lyr, cfg):
    lab = cfg.get("label")
    if not lab:
        return
    cim = lyr.getDefinition("V2")
    lc = cim.labelClasses[0]
    lc.expression = "[" + lab["field"] + "]"
    try:
        lc.expressionLanguage = "VBScript"
    except Exception:
        pass
    lc.visible = True
    lc.symbol = {"type": "CIMTextSymbol",
                 "fontFamilyName": "Microsoft YaHei",
                 "height": lab.get("size_pt", 7),
                 "fontStyleName": ("Italic" if lab.get("font_style") == "italic"
                                   else "Regular"),
                 "color": sym_color(lab.get("color", [20, 48, 74])),
                 "haloSize": 0.7,
                 "haloSymbol": {"type": "CIMPolygonSymbol",
                                "symbolLayers": [{"type": "CIMSolidFill",
                                 "color": {"type": "CIMRGBColor",
                                           "values": [255, 255, 255, 85]}}]}}
    cim.labelClasses = [lc]
    lyr.setDefinition(cim)
    lyr.showLabels = True


def fill_layout(lyt, ch):
    """模板布局的 {{占位符}} 填充(Pro 的 arcpy.mp 不能新建版式元素)。"""
    pairs = {"{{TITLE}}": ch["title"], "{{CHART_NO}}": ch["chart_no"],
             "{{SCALE}}": ch["scale"], "{{PROJECTION}}": ch["projection"],
             "{{SOUNDING_DATUM}}": u"深度基准面 " + ch["sounding_datum"],
             "{{HEIGHT_DATUM}}": u"高程基准面 " + ch["height_datum"],
             "{{NOTICE}}": u"演示产品, 不得用于航海"}
    hit = 0
    for el in lyt.listElements("TEXT_ELEMENT"):
        for old, new in pairs.items():
            if el.text and old in el.text:
                el.text = el.text.replace(old, new)
                hit += 1
    log(u"布局占位符填充 " + str(hit) + u" 项")


def main():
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
    if not root:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    pkg = os.path.join(root, "output", "arcgis")
    sym_dir = os.path.join(pkg, "symbols")
    advice = json.load(open(os.path.join(pkg, u"制图建议.json"),
                            encoding="utf-8"))
    ch = advice["chart"]

    aprx = (arcpy.mp.ArcGISProject(tpl) if tpl and os.path.exists(tpl)
            else arcpy.mp.ArcGISProject("CURRENT"))
    maps = aprx.listMaps("海图")
    m = maps[0] if maps else aprx.createMap("海图")

    log(u"[1/3] 加载图层 ...")
    for cfg in sorted(advice["layers"], key=lambda x: x.get("draw_order", 99)):
        gl = cfg.get("gpkg_layer")
        if not gl:
            continue
        gpkg = os.path.join(pkg, u"海图数据.gpkg")
        src = gpkg + "\\" + gl
        try:
            m.addDataFromPath(src)
        except Exception:
            src = os.path.join(pkg, "shp", gl + ".shp")
            if os.path.exists(src):
                m.addDataFromPath(src)
    log(u"[2/3] 符号化 + 标注 ...")
    for cfg in advice["layers"]:
        gl = cfg.get("gpkg_layer")
        cand = [l for l in m.listLayers() if l.name == gl] if gl else []
        if not cand:
            continue
        lyr = cand[0]
        apply_symbology(lyr, cfg, sym_dir)
        apply_labels(lyr, cfg)
        log(u"  " + cfg["name"])

    log(u"[3/3] 导出 ...")
    lyts = aprx.listLayouts()
    if lyts:
        fill_layout(lyts[0], ch)
        if pdf:
            p = os.path.join(pkg, u"Pro成品图.pdf")
            lyts[0].exportToPDF(p, resolution=300)
            log(u"PDF -> " + p)
        if tif:
            lyts[0].exportToTIFF(os.path.join(pkg, u"Pro成品图.tif"),
                                 resolution=300)
    else:
        log(u"工程无布局(Pro 不能凭空建版式); 请用模板 --template xx.aprx, "
            u"或在 Pro 中手动排版后导出")
    try:
        aprx.saveACopy(os.path.join(pkg, u"海图工程Pro.aprx"))
    except Exception:
        pass
    log(u"完成。")


if __name__ == "__main__":
    main()
