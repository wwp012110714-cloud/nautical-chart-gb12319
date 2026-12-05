# -*- coding: utf-8 -*-
u"""
成图体检(只读, 不改文件)
=========================
出图后核对: 页面尺寸 / 图框尺寸 / 比例尺 / 图幅四角 / 图层与符号类型。
四阶段跑完必看这一份, 比肉眼看图快。

用法: C:\\Python27\\ArcGIS10.8\\python.exe arcgis\\check_mxd.py
退出码: 0=通过  1=比例尺或图框不符
"""
import os
import sys
import traceback

import arcpy
import arcpy.mapping as mapping

import chart_frame

PKG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "output", "arcgis")
MXD = os.path.join(PKG, u"海图工程.mxd")
PRJ = os.path.join(PKG, u"_mercator.prj")


def log(m):
    if isinstance(m, str):
        m = m.decode("utf-8", "replace")
    print((u"[chk] " + m).encode("utf-8"))


def main():
    if not os.path.exists(MXD):
        log(u"缺 " + MXD + u"，先跑四阶段")
        return 1
    mxd = mapping.MapDocument(MXD)
    df = mapping.ListDataFrames(mxd)[0]

    ps = mxd.pageSize
    log(u"页面 %.1f x %.1f (版面单位; A1 横应为 841 x 594)"
        % (ps.width, ps.height))

    w, h = df.elementWidth, df.elementHeight
    log(u"图框 %.1f x %.1f @(%.1f,%.1f)  应 %.0f x %.0f @(%.0f,%.0f)"
        % (w, h, df.elementPositionX, df.elementPositionY,
           chart_frame.MAP_W, chart_frame.MAP_H,
           chart_frame.MAP_L, chart_frame.MAP_B))

    bad = 0
    if abs(df.scale - chart_frame.SCALE) > 0.5:
        log(u"比例尺 1:%.0f —— 与目标 1:%.0f 不符" % (df.scale, chart_frame.SCALE))
        bad += 1
    else:
        log(u"比例尺 1:%.0f OK" % df.scale)
    if abs(w - chart_frame.MAP_W) > 0.5 or abs(h - chart_frame.MAP_H) > 0.5:
        log(u"图框尺寸不符(应为 %.0f x %.0f mm)"
            % (chart_frame.MAP_W, chart_frame.MAP_H))
        bad += 1

    e = df.extent
    try:
        lo = chart_frame.lonlat(arcpy.Extent(e.XMin, e.YMin, e.XMax, e.YMax), PRJ)
        log(u"图幅 %.4f~%.4f E / %.4f~%.4f N" % (lo[0], lo[2], lo[1], lo[3]))
    except Exception as ex:
        log(u"经纬度反查失败: " + unicode(ex)[:80])

    layers = mapping.ListLayers(mxd, "", df)
    log(u"图层 %d 个:" % len(layers))
    for L in layers:
        try:
            kind = L.symbologyType
        except Exception:
            kind = u"?"
        log(u"   %-16s %s" % (L.name, kind))

    del mxd
    return 1 if bad else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        tb = traceback.format_exc()
        if isinstance(tb, unicode):
            tb = tb.encode("utf-8")
        sys.stdout.write(tb)
        sys.exit(1)
