# -*- coding: utf-8 -*-
u"""
ArcMap 10.8 成图 阶段一/四 (arcpy.mapping)
==========================================
ESRI A1 空白模板 -> 清空版面元素 -> 严格 1:50000 图框 -> 加 10 个图层
-> 另存 海图工程.mxd

本脚本只做"几何 + 图层"两件事, 符号与版面全部交给后面两个 ArcObjects 阶段:
  阶段一 make_chart_arcmap_arcpy.py  几何/比例尺/图层        (arcpy.mapping)
  阶段二 apply_symbols_ao.py         GB 12319 符号 + 注记     (ArcObjects)
  阶段三 layout_ao.py                图廓/图名/图例/比例尺条   (ArcObjects)
  阶段四 finalize_extent.py          重钉图框 -> 存盘 -> 导出  (arcpy.mapping)

为什么符号不在这里写: arcpy 10.8 的 updateLayerFromJSON 对本地 shp 静默失效
(不报错也不生效), 图片符号更是完全建不出来 —— 只有 ArcObjects 能写。
详见 arcgis/README_ArcMap本地出图.md。
"""
from __future__ import print_function
import glob
import io
import json
import os
import sys
import traceback

import arcpy
import arcpy.mapping as mapping

import chart_frame

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(ROOT, "output", "arcgis")
SHP = os.path.join(PKG, "shp")
SYM = os.path.join(PKG, "symbols")
PRJ = os.path.join(PKG, u"_mercator.prj")
OUT_MXD = os.path.join(PKG, u"海图工程.mxd")


def _arcgis_homes():
    u"""ArcGIS Desktop 安装目录候选(注册表优先, 再猜常见盘符)。"""
    homes = []
    try:
        import _winreg as winreg
    except ImportError:
        winreg = None
    if winreg:
        subs = [r"SOFTWARE\ESRI\Desktop10.%d" % i for i in (9, 8, 7, 6)]
        subs += ["SOFTWARE\\Wow6432Node\\" + s for s in subs]
        for sub in subs:
            try:
                k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, sub)
                homes.append(winreg.QueryValueEx(k, "InstallDir")[0])
            except Exception:
                pass
    for base in (r"C:\Program Files (x86)\ArcGIS", r"C:\Program Files\ArcGIS",
                 r"D:\ArcGIS", r"E:\ArcGIS"):
        homes += glob.glob(os.path.join(base, "Desktop10.*"))
    return homes


def resolve_template():
    u"""找 ISO A1 横(841x594mm)空白页面模板。

    必须是"空白"模板: 自带图例/比例尺/指北针的模板在 10.8 里删不掉
    (Legacy LegendElement 没有 delete(), LocateElements 也不认参数),
    会与自绘整饰重叠。ISO A1 Landscape.mxd 只有一个空数据框, 正好。
    可用环境变量 ARCGIS_A1_TEMPLATE 覆盖。
    """
    env = os.environ.get("ARCGIS_A1_TEMPLATE", "")
    if env and os.path.exists(env):
        return env
    exact = os.path.join("MapTemplates", "Standard Page Sizes",
                         "ISO (A) Page Sizes", "ISO A1 Landscape.mxd")
    for h in _arcgis_homes():
        p = os.path.join(h, exact)
        if os.path.exists(p):
            return p
    for h in _arcgis_homes():                    # 兜底: 任意 ISO A1
        for dirpath, _, files in os.walk(os.path.join(h, "MapTemplates")):
            for fn in files:
                low = fn.lower()
                if low.startswith("iso a1") and low.endswith(".mxd"):
                    return os.path.join(dirpath, fn)
    return None

SCALE = 50000.0
# 版面尺寸/位置(毫米)统一由 chart_frame 提供, 与 layout_ao.py 共用同一份常量。
MAP_L, MAP_B = chart_frame.MAP_L, chart_frame.MAP_B
MAP_W, MAP_H = chart_frame.MAP_W, chart_frame.MAP_H
BBOX = (121.46, 31.32, 121.77, 31.46)

# --------------------------------------------------------------- 图层(下->上)
LAYERS = [
    ("water",     u"海域"),
    ("land",      u"陆地"),
    ("areas",     u"浅滩 / 管线保护区"),
    ("contours",  u"等深线"),
    ("coastline", u"岸线"),
    ("lines",     u"航道 / 海底管线"),
    ("soundings", u"水深注记"),
    ("notes",     u"底质注记"),
    ("hazards",   u"碍航物"),
    ("aids",      u"助航标志"),
]
# 注记(字段/字号/颜色/斜体)只在 apply_symbols_ao.py 里定义一份, 见 set_label()。

# --------------------------------------------------------------- GB 配色
C_SEA = (198, 231, 245, 255)      # 海域浅蓝
C_LAND = (240, 233, 205, 255)     # 陆地浅黄褐
C_LAND_EDGE = (120, 105, 80, 255)
C_SHOAL = (168, 214, 236, 255)    # 浅滩
C_SHOAL_EDGE = (60, 130, 175, 255)
C_RES_FILL = (255, 226, 242, 255)  # 禁锚区
C_MAGENTA = (176, 0, 128, 255)
C_CONTOUR = (74, 134, 180, 255)
C_SAFETY = (0, 68, 136, 255)
C_COAST = (26, 26, 26, 255)
C_PIPE = (80, 80, 80, 255)
C_ANCH = (0, 100, 170, 255)
C_SOUND = (30, 60, 90, 255)
C_NOTE = (70, 70, 70, 255)


def log(msg):
    print((u"[arcpy] " + msg).encode("utf-8"))


def build_prj():
    wkt = (u'PROJCS["Mercator_Chart_31.39N",GEOGCS["GCS_WGS_1984",'
           u'DATUM["D_WGS_1984",SPHEROID["WGS_1984",6378137.0,298.257223563]],'
           u'PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]],'
           u'PROJECTION["Mercator"],PARAMETER["False_Easting",0.0],'
           u'PARAMETER["False_Northing",0.0],'
           u'PARAMETER["Central_Meridian",121.615],'
           u'PARAMETER["Standard_Parallel_1",31.39],UNIT["Meter",1.0]]')
    with io.open(PRJ, "w", encoding="utf-8") as f:
        f.write(wkt)


# --------------------------------------------------------------- 符号构造函数
def pms(fn, size, xoff=0.0, yoff=0.0):
    """图片标记符号(GB 海图专用图形), 与网页同一批 PNG。"""
    return {"type": "esriPMS",
            "url": os.path.join(SYM, fn).replace("\\", "/"),
            "contentType": "image/png",
            "width": size, "height": size,
            "angle": 0, "xoffset": xoff, "yoffset": yoff}


def sms(style, color, size, outline=None, ow=0.4):
    d = {"type": "esriSMS", "style": style, "color": color, "size": size,
         "angle": 0, "xoffset": 0, "yoffset": 0}
    d["outline"] = ({"type": "esriSLS", "style": "esriSLSSolid",
                     "color": outline, "width": ow}
                    if outline else
                    {"type": "esriSLS", "style": "esriSLSSolid",
                     "color": color, "width": 0.0})
    return d


def sls(style, color, width):
    return {"type": "esriSLS", "style": style, "color": color, "width": width}


def sfs(color, outline=None, ow=0.3, style="esriSFSSolid"):
    d = {"type": "esriSFS", "style": style, "color": color}
    d["outline"] = (sls("esriSLSSolid", outline, ow) if outline
                    else sls("esriSLSNull", (0, 0, 0, 0), 0.0))
    return d


def simple(sym, label=u""):
    return {"version": "1.0",
            "renderer": {"type": "simple", "label": label, "symbol": sym}}


def unique(field, infos, default, label=u""):
    return {"version": "1.0",
            "renderer": {"type": "uniqueValue", "label": label,
                         "field1": field,
                         "defaultSymbol": default, "defaultLabel": u"其它",
                         "uniqueValueInfos": infos}}


def uvi(value, sym, label=u""):
    return {"value": value, "label": label, "symbol": sym}


def build_styles():
    """返回 {图层名: layer-definition JSON dict}。"""
    st = {}

    st["water"] = simple(sfs(C_SEA), u"海域")
    st["land"] = simple(sfs(C_LAND, C_LAND_EDGE, 0.5), u"陆地")

    st["areas"] = unique(
        "gb_type",
        [uvi("shoal", sfs(C_SHOAL, C_SHOAL_EDGE, 0.4), u"浅滩 <5m"),
         uvi("restricted_area",
             sfs(C_RES_FILL, C_MAGENTA, 0.9, "esriSFSBackwardDiagonal"),
             u"禁锚区")],
        sfs(C_SHOAL, C_SHOAL_EDGE, 0.4), u"浅滩 / 管线保护区")

    st["contours"] = unique(
        "is_safety",
        [uvi(1, sls("esriSLSSolid", C_SAFETY, 1.1), u"安全等深线 9.5m"),
         uvi(0, sls("esriSLSSolid", C_CONTOUR, 0.3), u"等深线")],
        sls("esriSLSSolid", C_CONTOUR, 0.3), u"等深线")

    st["coastline"] = simple(sls("esriSLSSolid", C_COAST, 0.7), u"岸线")

    st["lines"] = unique(
        "gb_type",
        [uvi("deep_channel", sls("esriSLSDash", C_MAGENTA, 1.3), u"深水航道"),
         uvi("pipeline", sls("esriSLSDashDot", C_PIPE, 1.0), u"海底管线"),
         uvi("anchorage", sls("esriSLSDash", C_ANCH, 0.7), u"锚地")],
        sls("esriSLSSolid", C_ANCH, 0.7), u"航道 / 管线")

    st["soundings"] = simple(
        sms("esriSMSCircle", C_SOUND, 0.15, (0, 0, 0, 0), 0.0), u"水深注记")

    st["notes"] = simple(
        sms("esriSMSCross", C_NOTE, 1.8, C_NOTE, 0.3), u"底质注记")

    st["hazards"] = unique(
        "gb_type",
        [uvi("wreck_superstructure", pms("ic_wreck_super.png", 9.0),
             u"沉船(露出桅杆)"),
         uvi("wreck_dangerous", pms("ic_wreck_danger.png", 10.0), u"危险沉船")],
        pms("ic_wreck_danger.png", 10.0), u"碍航物")

    st["aids"] = unique(
        "gb_type",
        [uvi("lighthouse", pms("ic_lighthouse.png", 11.0), u"灯塔"),
         uvi("beacon", pms("ic_beacon.png", 9.0), u"灯桩"),
         uvi("beacon_special", pms("ic_buoy_special.png", 8.0), u"专用标"),
         uvi("buoy_lateral", pms("ic_buoy_port.png", 9.0), u"左侧标"),
         uvi("virtual_aton", pms("ic_virtual.png", 8.0), u"AIS 虚拟航标")],
        pms("ic_beacon.png", 8.0), u"助航标志")
    return st


def apply_style(mxd, df):
    st = build_styles()
    layers = dict((l.name, l) for l in mapping.ListLayers(mxd, "", df))
    ok = 0
    for name, cname in LAYERS:
        L = layers.get(cname)
        if L is None:
            log(u"  缺图层 " + cname)
            continue
        js = st.get(name)
        if not js:
            continue
        try:
            L.updateLayerFromJSON(json.dumps(js))
            ok += 1
            log(u"  符号 -> " + cname)
        except Exception as e:
            log(u"  符号失败 " + cname + u": " + unicode(e)[:110])
    log(u"已写入 %d 个图层符号" % ok)


def main():
    ch = json.load(io.open(os.path.join(PKG, u"制图建议.json"),
                           encoding="utf-8"))["chart"]
    build_prj()
    if os.path.exists(OUT_MXD):
        os.remove(OUT_MXD)

    tpl = resolve_template()
    if not tpl:
        log(u"找不到 ISO A1 空白模板 mxd。")
        log(u"  请在装有 ArcGIS Desktop 的机器上运行, 或设环境变量")
        log(u"  ARCGIS_A1_TEMPLATE=<...\\ISO A1 Landscape.mxd>")
        sys.exit(2)
    log(u"模板 " + tpl)

    mxd = mapping.MapDocument(tpl)
    df = mapping.ListDataFrames(mxd)[0]
    df.name = u"海图"
    log(u"页面 %.1f x %.1f (版面单位)" % (mxd.pageSize.width, mxd.pageSize.height))

    # 清空版面元素: 图廓/图例/比例尺/指北针全部由 layout_ao.py 用 ArcObjects 自绘
    for kind in ("GRAPHIC_ELEMENT", "TEXT_ELEMENT", "LEGEND_ELEMENT",
                 "MAPSURROUND_ELEMENT", "PICTURE_ELEMENT"):
        for e in mapping.ListLayoutElements(mxd, kind):
            try:
                e.delete()
            except Exception:
                pass
    log(u"版面已清空, 只剩数据框")

    # --- 投影与严格比例尺 (几何统一由 chart_frame 提供) ---
    # 曾经把英寸值赋给毫米版面, 数据框被压成 23mm, 比例尺跑到 1:1682580。
    # 现在: 固定 589x312mm 图面 -> 按 1:SCALE 反算范围 -> 中心交给 arcpy 投影。
    env = chart_frame.apply_frame(df, PRJ)
    log(u"图框 %.0f x %.0f mm @(%.0f,%.0f) 覆盖 %.2f x %.2f km 比例尺 1:%.0f"
        % (MAP_W, MAP_H, MAP_L, MAP_B, MAP_W * SCALE / 1e6,
           MAP_H * SCALE / 1e6, df.scale))
    lo = chart_frame.lonlat(env, PRJ)
    log(u"    经度 %.4f~%.4f  纬度 %.4f~%.4f" % (lo[0], lo[2], lo[1], lo[3]))

    # --- 图层(按 LAYERS 顺序添加, 后者在上) ---
    for name, cname in LAYERS:
        p = os.path.join(SHP, name + ".shp")
        if not os.path.exists(p):
            log(u"  跳过(缺数据) " + name)
            continue
        lyr = mapping.Layer(p)
        lyr.name = cname
        mapping.AddLayer(df, lyr, "AUTO_ARRANGE")
        # 标注统一交给 apply_symbols_ao.py(ArcObjects AnnotationProperties)做,
        # 这里若再设 labelClasses, 每个要素会印两遍(如 "15 15" 并排)。
        log(u"  + %s (%d)" % (cname,
                              int(arcpy.GetCount_management(p).getOutput(0))))

    # --- GB 符号: 不在这里做 ---
    # updateLayerFromJSON 对本地 shp 静默失效(不报错也不生效), 图片符号更建不出来;
    # 符号/注记统一由 apply_symbols_ao.py 用 ArcObjects 写入。
    # apply_style(mxd, df)

    mxd.saveACopy(OUT_MXD)
    log(u"保存 " + OUT_MXD)

    # 这里是阶段一的草稿导出, 仅供中途看效果; 阶段四会以钉正后的图框重新导出。
    for ext, fn in (("PDF", u"ArcMap成品图.pdf"), ("TIFF", u"ArcMap成品图.tif"),
                    ("PNG", u"ArcMap成品图.png")):
        out = os.path.join(PKG, fn)
        try:
            if ext == "PDF":
                mapping.ExportToPDF(mxd, out, resolution=300)
            elif ext == "TIFF":
                mapping.ExportToTIFF(mxd, out, resolution=300)
            else:
                mapping.ExportToPNG(mxd, out, resolution=110)
            log(u"草稿导出 %s" % fn)
        except Exception as e:
            log(u"导出失败 " + fn + u": " + unicode(e)[:90])


if __name__ == "__main__":
    try:
        main()
    except Exception:
        tb = traceback.format_exc()
        if isinstance(tb, unicode):
            tb = tb.encode("utf-8")
        sys.stdout.write(tb)
        sys.exit(1)
