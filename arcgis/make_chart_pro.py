# -*- coding: utf-8 -*-
"""
ArcGIS Pro 一键成图脚本 (arcpy) —— 智能制图工作流的 ArcGIS 生产端
================================================================
读取 output/arcgis/ 数据包(海图数据.gpkg + symbols/ + 制图建议.json),
在 ArcGIS Pro 中自动完成: 加载图层 -> GB 12319 符号化 -> 标注 -> 图廓整饰 -> 导出 PDF/TIFF。

【运行环境】ArcGIS Pro 3.x(自带 Python 3.9+, 仅 Pro 的 Python 有 arcpy)
【运行方式】ArcGIS Pro → 分析 → Python → 窗口, 执行:

    exec(open(r'D:\你的路径\nautical-chart-gb12319\arcgis\make_chart_arcpy.py',
              encoding='utf-8').read())

【说明】本脚本由智能制图工作流生成; 制图决策(图层顺序/符号映射/标注规则)
       来自制图建议.json —— 修改决策书即可改图, 无需改本脚本。
"""
import json
import os

import arcpy

# ============================================================ 配置区
# 工作区根目录(含 output/ 的目录)。留空则自动取本脚本上两级。
ROOT = r""  # 例如 r"D:\nautical-chart-gb12319"
EXPORT_PDF = True
EXPORT_TIFF = True
# ============================================================

if not ROOT:
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(ROOT, "output", "arcgis")
GPKG = os.path.join(PKG, "海图数据.gpkg")
SYM = os.path.join(PKG, "symbols")
ADVICE = json.load(open(os.path.join(PKG, "制图建议.json"), encoding="utf-8"))
CH = ADVICE["chart"]
arcpy.env.overwriteOutput = True


def sym_color(rgb):
    return {"type": "CIMRGBColor", "values": [rgb[0], rgb[1], rgb[2], 100]}


def simple_line(rgb, width_pt, dash=False):
    s = {"type": "CIMSimpleLineSymbol",
         "color": sym_color(rgb), "width": width_pt, "capStyle": "Round",
         "joinStyle": "Round"}
    if dash:
        s["dashStyle"] = "Dash"
    return s


def picture_marker(png_name, height_mm=3.2):
    return {"type": "CIMPictureMarker",
            "url": os.path.join(SYM, png_name),
            "size": height_mm * 2.8346,          # mm -> pt
            "anchorPoint": {"x": 0, "y": 0},
            "anchorPointUnits": "Relative"}


def apply_symbology(lyr, cfg):
    """按制图建议的 symbol 配置写入 CIM 符号。"""
    sym = cfg.get("symbol", {})
    stype = sym.get("type")
    cim = lyr.getDefinition("V2")
    if stype == "single_line":
        cim.renderer = {
            "type": "CIMSimpleRenderer",
            "symbol": {"type": "CIMLineSymbol", "symbolLayers": [
                simple_line(sym["color"], sym.get("width_pt", 1.0),
                            sym.get("dash", False))]},
            "label": cfg["name"]}
    elif stype == "single_fill":
        cim.renderer = {
            "type": "CIMSimpleRenderer",
            "symbol": {"type": "CIMPolygonSymbol", "symbolLayers": [
                {"type": "CIMSolidFill", "color": {"type": "CIMRGBColor",
                 "values": [0, 0, 0, 0]}},
                simple_line(sym["outline"], sym.get("outline_width_pt", 1.0),
                            sym.get("dash", False))]},
            "label": cfg["name"]}
    elif stype == "unique_values":
        field = sym["field"]
        groups = []
        if "picture_marker" in sym:
            for cls, png in sym["picture_marker"].items():
                groups.append({
                    "type": "CIMUniqueValueClass",
                    "values": [[cls]],
                    "symbol": {"type": "CIMPointSymbol",
                               "symbolLayers": [picture_marker(png)]},
                    "label": cls})
            cim.renderer = {
                "type": "CIMUniqueValueRenderer",
                "fields": [field], "groups": [
                    {"type": "CIMUniqueValueGroup",
                     "classes": groups}],
                "defaultLabel": "其他",
                "defaultSymbol": {"type": "CIMPointSymbol",
                                  "symbolLayers": [
                                      picture_marker("ic_anchor.png")]}}
        else:   # 线/面唯一值(如等深线 is_safety)
            for cls, style in sym["classes"].items():
                val = cls == "true"
                groups.append({
                    "type": "CIMUniqueValueClass",
                    "values": [[cls]],
                    "symbol": {"type": "CIMLineSymbol", "symbolLayers": [
                        simple_line(style["color"], style.get("width_pt", 0.7))]},
                    "label": ("安全等深线" if val else "等深线")})
            cim.renderer = {
                "type": "CIMUniqueValueRenderer",
                "fields": [field], "groups": [
                    {"type": "CIMUniqueValueGroup", "classes": groups}]}
    elif stype == "point_no_symbol":
        cim.renderer = {
            "type": "CIMSimpleRenderer",
            "symbol": {"type": "CIMPointSymbol", "symbolLayers": [
                {"type": "CIMVectorMarker", "enable": False,
                 "markerGraphics": []}]},
            "label": cfg["name"]}
    lyr.setDefinition(cim)


def apply_labels(lyr, cfg):
    """标注: 字段/字体/颜色按 GB 12319 注记规则。"""
    lab = cfg.get("label")
    if not lab:
        return
    cim = lyr.getDefinition("V2")
    lc = cim.labelClasses[0]
    lc.expression = f"[{lab['field']}]"
    lc.expressionLanguage = "VBScript"      # Pro 3.x 通用; 也可改 Arcade
    lc.maple = None
    lc.visible = True
    text = {
        "type": "CIMSymbolReference",
        "symbol": {
            "type": "CIMTextSymbol",
            "fontFamilyName": "Microsoft YaHei",
            "height": lab.get("size_pt", 7) * 2.8346 / 2.8346,  # pt
            "fontStyleName": ("Italic" if lab.get("font_style") == "italic"
                              else "Regular"),
            "symbol": {"type": "CIMPointSymbol", "symbolLayers": [
                {"type": "CIMVectorMarker", "markerGraphics": [
                    {"type": "CIMMarkerGraphic",
                     "symbol": {"type": "CIMTextSymbol",
                                "fontFamilyName": "Microsoft YaHei",
                                "height": lab.get("size_pt", 7),
                                "fontStyleName": (
                                    "Italic" if lab.get("font_style") == "italic"
                                    else "Regular")},
                     "geometry": {"x": 0, "y": 0},
                     "textString": ""}]}]},
            "color": sym_color(lab.get("color", [20, 48, 74])),
            "haloSize": 0.7,
            "haloSymbol": {"type": "CIMPolygonSymbol", "symbolLayers": [
                {"type": "CIMSolidFill",
                 "color": {"type": "CIMRGBColor",
                           "values": [255, 255, 255, 85]}}]}}}
    lc.symbol = text["symbol"] if isinstance(text, dict) else text
    cim.labelClasses = [lc]
    lyr.setDefinition(cim)
    if hasattr(lyr, "showLabels"):
        lyr.showLabels = True


def main():
    print("[1/5] 打开工程 ...")
    aprx = arcpy.mp.ArcGISProject("CURRENT")
    maps = aprx.listMaps("海图")
    m = maps[0] if maps else aprx.createMap("海图")

    print("[2/5] 加载图层(按制图建议的压盖顺序) ...")
    for cfg in sorted(ADVICE["layers"], key=lambda x: x.get("draw_order", 99)):
        gl = cfg.get("gpkg_layer")
        if not gl:
            continue
        m.addDataFromPath(os.path.join(GPKG) + "\\" + gl)
    arcpy.ClearWorkspaceCache_management()
    lyr_names = [l.name for l in m.listLayers()]

    print("[3/5] GB 12319 符号化 + 标注 ...")
    for cfg in ADVICE["layers"]:
        gl = cfg.get("gpkg_layer")
        if not gl:
            continue
        cand = [l for l in m.listLayers() if l.name == gl]
        if not cand:
            continue
        lyr = cand[0]
        apply_symbology(lyr, cfg)
        apply_labels(lyr, cfg)
        print(f"  {cfg['name']:<16} -> {gl}")

    print("[4/5] 图廓整饰(A3 横) ...")
    lyt = aprx.createLayout("海图成图")
    lyt.pageWidth, lyt.pageHeight = 420, 297     # A3 横(mm)
    mf = arcpy.mp.LayoutElement(lyt, "MAPFRAME", "NEW")
    mf.setExtent(m.getExtent())
    mf.elementWidth, mf.elementHeight = 360, 230
    mf.elementPositionX, mf.elementPositionY = 30, 40

    def add_text(x, y, w, h, text, size=12, bold=False, color=(23, 34, 43)):
        el = arcpy.mp.LayoutElement(lyt, "TEXT", "NEW")
        el.text = text
        el.elementPositionX, el.elementPositionY = x, y
        el.elementWidth, el.elementHeight = w, h
        el.fontSize = size
        el.fontBold = bold
        el.textSymbol.color = {"type": "CIMRGBColor",
                               "values": list(color) + [100]}
        return el

    ch = CH
    add_text(30, 275, 160, 14, ch["title"], size=22, bold=True)
    add_text(30, 262, 360, 12,
             f"图号 {ch['chart_no']}   比例尺 {ch['scale']}   "
             f"投影 {ch['projection']}   深度基准 {ch['sounding_datum']}   "
             f"高程基准 {ch['height_datum']}", size=8)
    add_text(30, 250, 360, 10,
             "资料来源: GEBCO 2020 / ©OpenStreetMap(ODbL) / OpenSeaMap; "
             "符号依 GB 12319-2022《中国海图图式》", size=7)
    add_text(30, 20, 260, 10,
             "演示产品, 不得用于航海; 正式出版须测绘资质与实测数据(GB 12327)",
             size=8, color=(194, 53, 44))
    add_text(310, 20, 80, 10,
             f"（{lyt.pageWidth - 60:.0f}×{lyt.pageHeight - 60:.0f}）mm",
             size=7)

    # 罗经花(图片元素)
    pic = arcpy.mp.LayoutElement(lyt, "PICTURE", "NEW")
    pic.sourceImage = os.path.join(SYM, "罗经花.png")
    pic.elementPositionX, pic.elementPositionY = 372, 240
    pic.elementWidth, pic.elementHeight = 26, 26

    print("[5/5] 导出 ...")
    if EXPORT_PDF:
        p = os.path.join(PKG, "ArcGIS成品图.pdf")
        lyt.exportToPDF(p, resolution=300)
        print("  PDF ->", p)
    if EXPORT_TIFF:
        p = os.path.join(PKG, "ArcGIS成品图.tif")
        lyt.exportToTIFF(p, resolution=300)
        print("  TIFF ->", p)
    aprx.saveACopy(os.path.join(PKG, "海图工程.aprx"))
    print("完成。工程已存为 海图工程.aprx")


if __name__ == "__main__":
    main()
