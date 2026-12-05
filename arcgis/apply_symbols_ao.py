# -*- coding: utf-8 -*-
u"""
ArcMap 第二阶段: 用 ArcObjects 写入 GB 12319 符号
=================================================
arcpy 建好的 海图工程.mxd 里, 图层用的是 ArcMap 默认配色。
10.8 的 arcpy.mapping 无法写符号(Layer.symbology 只读、updateLayerFromJSON 无效),
但 ArcObjects 的 IGeoFeatureLayer.Renderer 是可直接写的。

前置条件: 必须先 import arcpy 初始化许可, 否则 ArcObjects 全部返回 E_NOTIMPL。

用法: 先跑 make_chart_arcmap_arcpy.py, 再跑本脚本。
"""
import os
import sys
import traceback

import arcpy                     # 关键: 先初始化许可
import arcpy.mapping as mapping
from comtypes.client import CreateObject, GetModule

OLBDIR = r"D:\ArcGIS\Desktop10.8\com"
for _o in ("esriSystem.olb", "esriDisplay.olb", "esriGeometry.olb",
           "esriCarto.olb", "esriOutput.olb"):
    _p = os.path.join(OLBDIR, _o)
    if os.path.exists(_p):
        GetModule(_p)
import comtypes.gen.esriSystem as S      # noqa: E402
import comtypes.gen.esriDisplay as D     # noqa: E402
import comtypes.gen.esriGeometry as G    # noqa: E402
import comtypes.gen.esriCarto as C       # noqa: E402
import comtypes.gen.esriOutput as O      # noqa: E402

PKG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "output", "arcgis")
SYM = os.path.join(PKG, "symbols_bmp")
MXD = os.path.join(PKG, u"海图工程.mxd")

# esriUnits: esriMillimeters = 7
# esriSimpleLineStyle: Solid 0, Dash 1, Dot 2, DashDot 3, DashDotDot 4, Null 5
# esriSimpleFillStyle: Solid 0, Null 1, Hatch 2, BackwardDiagonal 3, Cross 4
# esriSimpleMarkerStyle: Circle 0, Square 1, Cross 2, X 3, Diamond 4, Triangle 5
# esriIPictureType: Bitmap 0, Metafile 1, Gif 2, Jpg 3, Png 4
# 10.8 下 BMP 最稳(PNG 带 alpha 时 PMS 渲染不出来)
BMP = 0

# ------------------------------------------------------------ GB 配色
C_SEA = (198, 231, 245)
C_LAND = (240, 233, 205)
C_LAND_EDGE = (120, 105, 80)
C_SHOAL = (168, 214, 236)
C_SHOAL_EDGE = (60, 130, 175)
C_RES = (255, 226, 242)
C_MAGENTA = (176, 0, 128)
C_CONTOUR = (74, 134, 180)
C_SAFETY = (0, 68, 136)
C_COAST = (26, 26, 26)
C_PIPE = (80, 80, 80)
C_ANCH = (0, 100, 170)
C_SOUND = (30, 60, 90)
C_NOTE = (70, 70, 70)


def log(m):
    if isinstance(m, str):
        m = m.decode("utf-8", "replace")
    print((u"[sym] " + m).encode("utf-8"))


def rgb(t):
    c = CreateObject(D.RgbColor, interface=D.IRgbColor)
    c.Red, c.Green, c.Blue = t[0], t[1], t[2]
    c.NullColor = False
    return c.QueryInterface(D.IColor)


def line(t, w, style=0):
    s = CreateObject(D.SimpleLineSymbol, interface=D.ISimpleLineSymbol)
    s.Color = rgb(t)
    s.Width = float(w)
    s.Style = style
    return s.QueryInterface(D.ISymbol)


def fill(t, edge=None, ew=0.3, style=0):
    s = CreateObject(D.SimpleFillSymbol, interface=D.ISimpleFillSymbol)
    s.Color = rgb(t)
    s.Style = style
    o = s.Outline.QueryInterface(D.ISimpleLineSymbol)
    if edge is None:
        o.Style = 5                     # esriSLSNull
        o.Width = 0.0
    else:
        o.Color = rgb(edge)
        o.Width = float(ew)
        o.Style = 0
    s.Outline = o.QueryInterface(D.ILineSymbol) if hasattr(D, "ILineSymbol") else o
    return s.QueryInterface(D.ISymbol)


def marker(t, size, style=0, edge=None):
    s = CreateObject(D.SimpleMarkerSymbol, interface=D.ISimpleMarkerSymbol)
    s.Style = style
    s.Size = float(size)
    s.Color = rgb(t)
    if edge is None:
        s.Outline = False
    else:
        s.Outline = True
        s.OutlineColor = rgb(edge)
        s.OutlineSize = 0.3
    return s.QueryInterface(D.ISymbol)


def picture(fn, size):
    s = CreateObject(D.PictureMarkerSymbol, interface=D.IPictureMarkerSymbol)
    p = os.path.join(SYM, fn)
    s.CreateMarkerSymbolFromFile(BMP, p)
    s.Size = float(size)
    s.XOffset = 0.0
    s.YOffset = 0.0
    s.Angle = 0.0
    # 10.x 对 alpha 通道支持差, 用白底图 + 白色设为透明色
    try:
        s.BitmapTransparencyColor = rgb((255, 255, 255))
    except Exception:
        pass
    return s.QueryInterface(D.ISymbol)


def simple_renderer(sym, label):
    r = CreateObject(C.SimpleRenderer, interface=C.ISimpleRenderer)
    r.Symbol = sym
    r.Label = label
    return r.QueryInterface(C.IFeatureRenderer)


def uv_renderer(field, pairs, default_sym, label):
    u"""pairs: [(value, label, symbol), ...]"""
    r = CreateObject(C.UniqueValueRenderer, interface=C.IUniqueValueRenderer)
    step = "new"
    try:
        step = "FieldCount"
        r.FieldCount = 1
        step = "Field"
        r.Field[0] = unicode(field)
        step = "DefaultSymbol"
        r.DefaultSymbol = default_sym
        for val, lab, sym in pairs:
            step = "AddValue:" + str(val)
            r.AddValue(unicode(val), unicode(lab), sym)
            try:
                r.Label[unicode(val)] = unicode(lab)   # 图例显示中文
            except Exception:
                pass
        # 这两项顺序敏感: 必须在 AddValue 之后设, 否则 10.8 报参数错误
        for step, fn in (("UseDefaultSymbol",
                          lambda: setattr(r, "UseDefaultSymbol", True)),
                         ("DefaultLabel",
                          lambda: setattr(r, "DefaultLabel", unicode(label)))):
            try:
                fn()
            except Exception as e:
                log(u"    (%s 跳过: %s)" % (step, unicode(e)[:60]))
        step = "QI"
        return r.QueryInterface(C.IFeatureRenderer)
    except Exception as e:
        log(u"    uv 失败于 [%s] %s" % (step, unicode(e)[:110]))
        raise


def text_symbol(size, color=(26, 26, 26), bold=False, italic=False, font=None):
    ts = CreateObject(D.TextSymbol, interface=D.ITextSymbol)
    ts.Color = rgb(color)
    ts.Size = float(size)
    f = ts.Font
    try:
        f.Name = font or u"宋体"
        f.Bold = bold
        f.Italic = italic
    except Exception:
        pass
    ts.Font = f
    return ts.QueryInterface(D.ITextSymbol)


def set_label(geo_fl, field, size, color, italic=False, font=None):
    try:
        props = CreateObject(C.LabelEngineLayerProperties,
                             interface=C.ILabelEngineLayerProperties)
        props.Expression = u"[" + field + u"]"
        props.Symbol = text_symbol(size, color, False, italic, font)
        coll = geo_fl.AnnotationProperties
        # 必须清掉 ArcMap 自动生成的默认标注类, 否则它会拿第一个文本字段
        # (gb_type) 当表达式, 把 "sounding"/"contour" 印满全图。
        try:
            coll.Clear()
        except Exception:
            pass
        coll.Add(props.QueryInterface(C.IAnnotateLayerProperties))
        geo_fl.DisplayAnnotation = True
        return True
    except Exception as e:
        log(u"  标注失败 " + field + u": " + unicode(e)[:110])
        return False


# ------------------------------------------------------------ 各图层样式
def build(layer_name, geo_fl):
    u"""按图层中文名写入 renderer + 标注; 返回 True 表示成功。"""
    n = layer_name
    if n.startswith(u"海域"):
        geo_fl.Renderer = simple_renderer(fill(C_SEA), u"海域")
        return True
    if n.startswith(u"陆地"):
        geo_fl.Renderer = simple_renderer(fill(C_LAND, C_LAND_EDGE, 0.5), u"陆地")
        return True
    if n.startswith(u"浅滩"):
        geo_fl.Renderer = uv_renderer(
            "gb_type",
            [(u"shoal", u"浅滩 <5m", fill(C_SHOAL, C_SHOAL_EDGE, 0.4)),
             (u"restricted_area", u"禁锚区",
              fill(C_RES, C_MAGENTA, 0.9, 1))],
            fill(C_SHOAL, C_SHOAL_EDGE, 0.4), u"浅滩 / 管线保护区")
        set_label(geo_fl, "name", 6.0, (110, 60, 150))
        return True
    if n.startswith(u"等深线"):
        geo_fl.Renderer = uv_renderer(
            "is_safety",
            [(u"1", u"安全等深线 9.5m", line(C_SAFETY, 1.1)),
             (u"0", u"等深线", line(C_CONTOUR, 0.3))],
            line(C_CONTOUR, 0.3), u"等深线")
        set_label(geo_fl, "level_m", 5.5, (0, 110, 190))
        return True
    if n.startswith(u"岸线"):
        geo_fl.Renderer = simple_renderer(line(C_COAST, 0.7), u"岸线")
        return True
    if n.startswith(u"航道"):
        geo_fl.Renderer = uv_renderer(
            "gb_type",
            [(u"deep_channel", u"深水航道", line(C_MAGENTA, 1.3, 1)),
             (u"pipeline", u"海底管线", line(C_PIPE, 1.0, 3)),
             (u"anchorage", u"锚地", line(C_ANCH, 0.7, 1))],
            line(C_ANCH, 0.7, 1), u"航道 / 管线")
        set_label(geo_fl, "name", 5.5, (0, 130, 140))
        return True
    if n.startswith(u"水深"):
        geo_fl.Renderer = simple_renderer(marker(C_SOUND, 0.4), u"水深注记")
        set_label(geo_fl, "depth_m", 5.0, C_SOUND, True, u"Times New Roman")
        return True
    if n.startswith(u"底质"):
        geo_fl.Renderer = simple_renderer(marker(C_NOTE, 1.6, 2, C_NOTE),
                                          u"底质注记")
        set_label(geo_fl, "note", 5.0, C_NOTE)
        return True
    if n.startswith(u"碍航物"):
        geo_fl.Renderer = uv_renderer(
            "gb_type",
            [(u"wreck_superstructure", u"沉船(露出桅杆)",
              picture("ic_wreck_super.bmp", 11.0)),
             (u"wreck_dangerous", u"危险沉船",
              picture("ic_wreck_danger.bmp", 12.0))],
            picture("ic_wreck_danger.bmp", 12.0), u"碍航物")
        set_label(geo_fl, "name", 6.5, (176, 0, 0))
        return True
    if n.startswith(u"助航"):
        geo_fl.Renderer = uv_renderer(
            "gb_type",
            [(u"lighthouse", u"灯塔", picture("ic_lighthouse.bmp", 13.0)),
             (u"beacon", u"灯桩", picture("ic_beacon.bmp", 11.0)),
             (u"beacon_special", u"专用标", picture("ic_buoy_special.bmp", 12.0)),
             (u"buoy_lateral", u"左侧标", picture("ic_buoy_port.bmp", 11.0)),
             (u"virtual_aton", u"AIS 虚拟航标", picture("ic_virtual.bmp", 12.0))],
            picture("ic_beacon.bmp", 12.0), u"助航标志")
        set_label(geo_fl, "name", 5.5, (138, 0, 112))
        return True
    return False


def main():
    if not os.path.exists(MXD):
        log(u"缺 " + MXD + u", 请先跑 make_chart_arcmap_arcpy.py")
        return 1

    doc = CreateObject(C.MapDocument, interface=C.IMapDocument)
    doc.Open(MXD)
    av = doc.ActiveView.QueryInterface(C.IActiveView)
    mp = av.FocusMap.QueryInterface(C.IMap)
    log(u"图层数 %d" % mp.LayerCount)

    ok = 0
    for i in range(mp.LayerCount):
        lyr = mp.Layer[i]
        try:
            fl = lyr.QueryInterface(C.IFeatureLayer)
            geo = lyr.QueryInterface(C.IGeoFeatureLayer)
        except Exception:
            continue
        nm = fl.Name
        try:
            # 不随比例缩放符号, 否则 1:50000 下图标会被压到几像素
            try:
                geo.ScaleSymbols = False
            except Exception:
                pass
            if build(nm, geo):
                ok += 1
                log(u"  符号 OK  " + nm)
            else:
                log(u"  未匹配   " + nm)
        except Exception as e:
            log(u"  失败 " + nm + u": " + unicode(e)[:130])

    log(u"共写入 %d 个图层" % ok)
    av.Refresh()
    doc.Save()
    log(u"已保存 " + MXD)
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
