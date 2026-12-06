# -*- coding: utf-8 -*-
u"""
ArcMap 第三阶段: 版面整饰(自绘图例 + 比例尺条 + 指北针)
=====================================================
不用 ILegend —— 10.8 的图例 patch 对图片符号渲染不出来, 位置也难控。
这里用 IGraphicsContainer 逐个放元素, 图例图标直接引用与网页相同的 BMP,
因此图例形状与图面/网页完全一致。

用法: make_chart_arcmap_arcpy.py -> apply_symbols_ao.py -> 本脚本 -> export_mxd.py
"""
import os
import sys
import traceback

import arcpy                       # 先初始化许可
from comtypes.client import CreateObject, GetModule

OLBDIR = r"D:\ArcGIS\Desktop10.8\com"
for _o in ("esriSystem.olb", "esriDisplay.olb", "esriGeometry.olb",
           "esriCarto.olb"):
    _p = os.path.join(OLBDIR, _o)
    if os.path.exists(_p):
        GetModule(_p)
import comtypes.gen.esriDisplay as D   # noqa
import comtypes.gen.esriGeometry as G  # noqa
import comtypes.gen.esriCarto as C     # noqa

PKG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "output", "arcgis")
SYMB = os.path.join(PKG, "symbols_bmp")
MXD = os.path.join(PKG, u"海图工程.mxd")

import chart_frame

PAGE_W, PAGE_H = chart_frame.PAGE_W, chart_frame.PAGE_H
# 图面位置/尺寸与 arcpy 阶段共用 chart_frame 的一份常量, 不会错位
MAP_L, MAP_B = chart_frame.MAP_L, chart_frame.MAP_B
MAP_W, MAP_H = chart_frame.MAP_W, chart_frame.MAP_H

C_TEXT = (26, 26, 26)
C_MAGENTA = (176, 0, 128)
C_BLUE = (74, 134, 180)
C_SAFETY = (0, 68, 136)
C_PIPE = (80, 80, 80)
C_ANCH = (0, 100, 170)
C_SEA = (198, 231, 245)
C_LAND = (240, 233, 205)
C_SHOAL = (168, 214, 236)
C_RES = (255, 226, 242)


def log(m):
    if isinstance(m, str):
        m = m.decode("utf-8", "replace")
    print((u"[lay] " + m).encode("utf-8"))


# --------------------------------------------------------------- 基础构造
def rgb(t):
    c = CreateObject(D.RgbColor, interface=D.IRgbColor)
    c.Red, c.Green, c.Blue = t[0], t[1], t[2]
    return c.QueryInterface(D.IColor)


def pt(x, y):
    p = CreateObject(G.Point)
    p.QueryInterface(G.IPoint).PutCoords(float(x), float(y))
    return p


def _addp(pc, x, y):
    """comtypes 下 IPointCollection.AddPoint 只接受单参数(追加到末尾)。"""
    pc.AddPoint(pt(x, y))


def env(x0, y0, x1, y1):
    e = CreateObject(G.Envelope)
    e.QueryInterface(G.IEnvelope).PutCoords(float(x0), float(y0),
                                            float(x1), float(y1))
    return e.QueryInterface(G.IGeometry)


def line_sym(t, w, style=0):
    s = CreateObject(D.SimpleLineSymbol, interface=D.ISimpleLineSymbol)
    s.Color = rgb(t)
    s.Width = float(w)
    s.Style = style
    return s.QueryInterface(D.ISymbol)


def fill_sym(t, edge=None, ew=0.4, style=0):
    s = CreateObject(D.SimpleFillSymbol, interface=D.ISimpleFillSymbol)
    s.Color = rgb(t)
    s.Style = style
    o = s.Outline.QueryInterface(D.ISimpleLineSymbol)
    if edge is None:
        o.Style = 5
        o.Width = 0.0
    else:
        o.Color = rgb(edge)
        o.Width = float(ew)
        o.Style = 0
    return s.QueryInterface(D.ISymbol)


# --------------------------------------------------------------- 元素
def add_rect(gc, x0, y0, x1, y1, sym):
    pl = CreateObject(G.Polyline)
    pc = pl.QueryInterface(G.IPointCollection)
    for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)):
        _addp(pc, x, y)
    el = CreateObject(C.LineElement)
    le = el.QueryInterface(C.ILineElement)
    le.Symbol = sym
    e = el.QueryInterface(C.IElement)
    e.Geometry = pl.QueryInterface(G.IGeometry)
    gc.AddElement(e, 0)


def add_line(gc, x0, y0, x1, y1, sym):
    pl = CreateObject(G.Polyline)
    pc = pl.QueryInterface(G.IPointCollection)
    for x, y in ((x0, y0), (x1, y1)):
        _addp(pc, x, y)
    el = CreateObject(C.LineElement)
    el.QueryInterface(C.ILineElement).Symbol = sym
    e = el.QueryInterface(C.IElement)
    e.Geometry = pl.QueryInterface(G.IGeometry)
    gc.AddElement(e, 0)


def add_poly(gc, x0, y0, x1, y1, sym):
    pg = CreateObject(G.Polygon)
    pc = pg.QueryInterface(G.IPointCollection)
    for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)):
        _addp(pc, x, y)
    el = CreateObject(C.PolygonElement)
    try:
        el.QueryInterface(C.IFillShapeElement).Symbol = sym
    except Exception:
        pass
    e = el.QueryInterface(C.IElement)
    e.Geometry = pg.QueryInterface(G.IGeometry)
    gc.AddElement(e, 0)


def add_picture(gc, x0, y0, size, fn):
    p = os.path.join(SYMB, fn)
    if not os.path.exists(p):
        return False
    el = CreateObject(C.PictureElement)
    pe = el.QueryInterface(C.IPictureElement)
    try:
        pe.ImportPictureFromFile(p)
    except Exception as e:
        log(u"  图片失败 " + fn + u": " + unicode(e)[:80])
        return False
    pe.MaintainAspectRatio = True
    pe.SavePictureInDocument = True
    e = el.QueryInterface(C.IElement)
    e.Geometry = env(x0, y0, x0 + size, y0 + size)
    gc.AddElement(e, 0)
    return True


def text_sym(size, color=C_TEXT, bold=False, font=u"宋体", italic=False):
    ts = CreateObject(D.TextSymbol, interface=D.ITextSymbol)
    ts.Color = rgb(color)
    ts.Size = float(size)
    f = ts.Font
    try:
        f.Name = font
        f.Bold = bold
        f.Italic = italic
    except Exception:
        pass
    ts.Font = f
    return ts.QueryInterface(D.ITextSymbol)


def add_text(gc, x0, y0, x1, y1, txt, ts, ha=0, va=3):
    el = CreateObject(C.TextElement)
    ti = el.QueryInterface(C.ITextElement)
    ti.Text = txt
    t = ti.Symbol
    t.Color = ts.Color
    t.Size = ts.Size
    t.Font = ts.Font
    t.HorizontalAlignment = ha      # 0=left 1=center 2=right
    t.VerticalAlignment = va        # 0=top 1=center 2=baseline 3=bottom
    ti.Symbol = t
    e = el.QueryInterface(C.IElement)
    e.Geometry = env(x0, y0, x1, y1)
    gc.AddElement(e, 0)


# --------------------------------------------------------------- 版面
def purge(gc):
    u"""删掉除地图框外的全部元素。
    arcpy 的 LegendElement/MapSurroundElement/PictureElement 没有 delete 方法,
    只能用 IGraphicsContainer.DeleteElement。
    Next() 到末尾不返回 None(会重头循环), 所以每次 Reset 只删"第一个非地图框元素",
    删掉后重新 Reset, 直到只剩地图框。"""
    killed = 0
    for _ in range(400):
        gc.Reset()
        target = None
        el = gc.Next()
        guard = 0
        while el is not None and guard < 800:
            guard += 1
            try:
                el.QueryInterface(C.IMapFrame)
            except Exception:
                target = el
                break
            el = gc.Next()
        if target is None:
            break
        try:
            gc.DeleteElement(target)
            killed += 1
        except Exception as e:
            log(u"  删除失败: " + unicode(e)[:80])
            break
    log(u"清除旧元素 %d 个" % killed)
    return killed


def draw_frame(gc):
    add_rect(gc, 19, 13, 831, 585, line_sym(C_TEXT, 0.9))
    add_rect(gc, 21, 15, 829, 583, line_sym(C_TEXT, 0.4))
    add_rect(gc, MAP_L, MAP_B, MAP_L + MAP_W, MAP_B + MAP_H,
             line_sym(C_TEXT, 0.7))


def draw_title(gc, chart_no, title=None, place=None, scale=None):
    x0, x1 = 29.0, 618.0
    # 标题区必须在图框底边(MAP_B=160)以下, 否则字会压在图廓线上
    # 图名/图号/比例尺全部取自制图决策书(源自 spec.json), 不写死
    add_text(gc, x0, 141, x1, 155, title or u"未命名海图",
             text_sym(22, C_TEXT, True), 1, 1)
    add_text(gc, x0, 131, x1, 140, place or u"",
             text_sym(10.5, C_TEXT), 1, 1)
    add_line(gc, x0, 127, x1, 127, line_sym(C_TEXT, 0.5))

    rows = [
        (u"图　号", chart_no),
        (u"比 例 尺", scale or u"1 : 50 000"),
        (u"投　影", u"墨卡托投影（基准纬线 31°23′N）"),
        (u"坐 标 系", u"WGS-84"),
        (u"深度基准", u"理论最低潮面"),
        (u"高程基准", u"1985 国家高程基准"),
        (u"安全水深", u"9.5 m（吃水 9.0 m + 0.5 m 富余）"),
    ]
    y = 117.0
    for k, v in rows:
        add_text(gc, x0 + 4, y, x0 + 34, y + 8, k, text_sym(8.5, C_TEXT, True), 0, 1)
        add_text(gc, x0 + 36, y, 330, y + 8, v, text_sym(8.5, C_TEXT), 0, 1)
        y -= 8.4
    add_line(gc, x0, 54, x1, 54, line_sym(C_TEXT, 0.4))
    add_text(gc, x0 + 4, 44, x1, 52, u"制图　 AI 海图制图工作流 / ArcGIS 10.8"
             u"　　　　成图日期　 2026-12-06", text_sym(8.0, C_TEXT), 0, 1)
    add_text(gc, x0 + 4, 28, x1, 40, u"本图不得用于航海！",
             text_sym(13, (176, 0, 0), True), 0, 1)


def draw_notes(gc, dq=None):
    x0, x1 = 630.0, 826.0
    y = 190.0
    add_text(gc, x0, y, x1, y + 9, u"制图说明", text_sym(9.0, C_TEXT, True), 0, 1)
    add_line(gc, x0, y - 2, x1, y - 2, line_sym(C_TEXT, 0.4))
    lines = []
    note = (dq or {}).get(u"note")
    if note:
        # 按宽度折行, 供图廓内展示(与网页/GeoJSON 同源)
        note = note.replace(u"; ", u"；")
        while len(note) > 42:
            cut = note.rfind(u"；", 0, 43)
            if cut < 20:
                cut = 42
            lines.append(u"　" + note[:cut + 1])
            note = note[cut + 1:]
        lines.append(u"　" + note)
    lines += [
        u"1. 资料来源：水深 GEBCO 2020（约 450 m 网格）；岸线 © OpenStreetMap（ODbL）；",
        u"　  助航标志 OpenSeaMap / 海事通告；AIS 虚拟航标。",
        u"2. 深水航道、浅滩范围、管线禁锚区为公开数据派生要素（GEBCO 网格 / OSM 管线",
        u"　  两侧 500 m 缓冲），非实测，仅示意。",
        u"3. 等深线 5/10/20/30/50 m，9.5 m 安全等深线加粗；水深注记为网格插值值，不作",
        u"　  测深精度依据（GB 12327 要求实测海道测量数据）。",
        u"4. 本图为制图工作流演示产品，不满足航行用图要求。",
    ]
    yy = y - 9
    for t in lines:
        add_text(gc, x0, yy, x1, yy + 6, t, text_sym(7.2, C_TEXT), 0, 1)
        yy -= 6.0


def draw_legend(gc, present=None, sides=None):
    u"""自绘图例: 两栏, 图标直接用 symbols_bmp。只列本图出现的符号。"""
    present = present or set()
    sides = sides or set()

    def _has(req):
        if not req or not present:      # 无清单时保持旧行为(全列)
            return True
        if ":" in req:
            t, s = req.split(":", 1)
            return t in present and (s in sides or not sides)
        return req in present

    X0, X1 = 630.0, 826.0
    top = 470.0
    add_text(gc, X0, top, X1, top + 12, u"图　　例", text_sym(12, C_TEXT, True), 1, 1)
    add_line(gc, X0, top - 3, X1, top - 3, line_sym(C_TEXT, 0.5))

    items = [
        ("line", C_TEXT, 0.9, 0, u"岸线", None),
        ("line", C_BLUE, 0.35, 0, u"等深线", None),
        ("line", C_SAFETY, 1.4, 0, u"安全等深线 9.5 m", None),
        ("line", C_MAGENTA, 1.5, 1, u"深水航道（示意）", "deep_channel"),
        ("line", C_PIPE, 1.1, 3, u"海底管线", "pipeline"),
        ("line", C_ANCH, 0.8, 1, u"锚地界线", "anchorage"),
        ("fill", C_SHOAL, (60, 130, 175), 0, u"浅滩 <5 m", "shoal"),
        ("fill", C_RES, C_MAGENTA, 0, u"禁锚区（管线保护区）", "restricted_area"),
        ("fill", C_SEA, None, 0, u"海域", None),
        ("fill", C_LAND, (120, 105, 80), 0, u"陆地", None),
        ("icon", "ic_lighthouse.bmp", 9.0, None, u"灯塔", "lighthouse"),
        ("icon", "ic_beacon.bmp", 8.0, None, u"灯桩", "beacon"),
        ("icon", "ic_buoy_special.bmp", 8.0, None, u"专用标 / 系船浮筒",
         "beacon_special"),
        ("icon", "ic_buoy_port.bmp", 8.0, None, u"左侧标", "buoy_lateral:port"),
        ("icon", "ic_buoy_star.bmp", 8.0, None, u"右侧标",
         "buoy_lateral:starboard"),
        ("icon", "ic_virtual.bmp", 8.0, None, u"AIS 虚拟航标", "virtual_aton"),
        ("icon", "ic_wreck_super.bmp", 8.0, None, u"沉船（露出桅杆）",
         "wreck_superstructure"),
        ("icon", "ic_anchor.bmp", 8.0, None, u"其他海图标志(OSM 未分类)",
         "seamark_other"),
        ("text", u"12.3", 8.0, None, u"水深注记（米，斜体为实测）", None),
    ]
    y = top - 13.0
    for kind, a, b, d, label, req in items:
        if not _has(req):
            continue
        if kind == "line":
            add_line(gc, X0 + 2, y + 3.0, X0 + 26, y + 3.0, line_sym(a, b, d))
        elif kind == "fill":
            add_poly(gc, X0 + 2, y - 1, X0 + 26, y + 7, fill_sym(a, b, 0.6, d or 0))
        elif kind == "icon":
            add_picture(gc, X0 + 9, y - 1.5, b * 0.42, a)
        else:
            add_text(gc, X0 + 2, y, X0 + 26, y + 6, a,
                     text_sym(b, C_TEXT, False, u"Times New Roman"), 1, 1)
        add_text(gc, X0 + 29, y, X1, y + 6, label, text_sym(7.6, C_TEXT), 0, 1)
        y -= 13.6
    add_line(gc, X0, y + 7, X1, y + 7, line_sym(C_TEXT, 0.4))


def draw_scale(gc):
    u"""交替比例尺条, 每格 2 km。"""
    x0, y0 = 380.0, 96.0
    seg = 2000.0 / 50000.0 * 1000.0        # 40 mm
    h = 3.2
    for i in range(4):
        xa = x0 + i * seg
        if i % 2 == 0:
            add_poly(gc, xa, y0, xa + seg, y0 + h, fill_sym((0, 0, 0), (0, 0, 0), 0.3))
        else:
            add_rect(gc, xa, y0, xa + seg, y0 + h, line_sym(C_TEXT, 0.4))
    for i in range(5):
        add_text(gc, x0 + i * seg - 6, y0 - 8, x0 + i * seg + 6, y0 - 1,
                 unicode(i * 2), text_sym(7.0, C_TEXT), 1, 1)
    add_text(gc, x0 + 4 * seg + 2, y0 - 8, x0 + 4 * seg + 16, y0 - 1,
             u"公里", text_sym(7.0, C_TEXT), 0, 1)
    add_text(gc, x0, y0 + 6, x0 + 90, y0 + 14, u"比例尺  1 : 50 000",
             text_sym(8.5, C_TEXT, True), 0, 1)


def draw_north(gc):
    cx, by = 570.0, 92.0
    # 北针: 两个三角
    def tri(pts, color):
        pg = CreateObject(G.Polygon)
        pc = pg.QueryInterface(G.IPointCollection)
        for x, y in pts:
            _addp(pc, x, y)
        el = CreateObject(C.PolygonElement)
        try:
            el.QueryInterface(C.IFillShapeElement).Symbol = fill_sym(color, (0, 0, 0), 0.4)
        except Exception:
            pass
        e = el.QueryInterface(C.IElement)
        e.Geometry = pg.QueryInterface(G.IGeometry)
        gc.AddElement(e, 0)

    tri([(cx, by + 34), (cx - 7, by), (cx, by + 6)], (0, 0, 0))
    tri([(cx, by + 34), (cx + 7, by), (cx, by + 6)], (255, 255, 255))
    add_text(gc, cx - 8, by + 38, cx + 8, by + 50, u"N", text_sym(12, C_TEXT, True), 1, 1)


def main():
    if not os.path.exists(MXD):
        log(u"缺 " + MXD)
        return 1
    doc = CreateObject(C.MapDocument, interface=C.IMapDocument)
    doc.Open(MXD)
    pl = doc.PageLayout.QueryInterface(C.IPageLayout)
    gc = pl.QueryInterface(C.IGraphicsContainer)
    pg = pl.Page.QueryInterface(C.IPage)
    pg.Units = 7
    pg.PutCustomSize(PAGE_W, PAGE_H)

    purge(gc)

    import json, io
    cfg = json.load(io.open(os.path.join(PKG, u"制图建议.json"),
                            encoding="utf-8"))
    ch = cfg["chart"]
    present = set(cfg.get("legend_types") or [])
    sides = set(cfg.get("buoy_sides") or [])

    draw_frame(gc)
    draw_title(gc, ch["chart_no"], ch.get("title"), ch.get("place"),
               ch.get("scale"))
    draw_notes(gc, cfg.get("data_quality"))
    draw_legend(gc, present, sides)
    draw_scale(gc)
    draw_north(gc)
    log(u"版面元素绘制完成")

    doc.Save()
    log(u"已保存")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        tb = traceback.format_exc()
        if isinstance(tb, unicode):
            tb = tb.encode("utf-8")
        sys.stdout.write(tb)
        sys.exit(1)
