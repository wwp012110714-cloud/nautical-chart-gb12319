# -*- coding: utf-8 -*-
u"""导出 mxd 为 PDF/TIFF/PNG (300dpi)。

路径全部由本文件位置推导, 换机器/换目录不用改代码。
开关(环境变量): CHART_NO_PDF=1 / CHART_NO_TIF=1 / CHART_NO_PNG=1
"""
import os
import sys
import traceback

import arcpy
import arcpy.mapping as mapping

PKG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "output", "arcgis")
MXD = os.path.join(PKG, u"海图工程.mxd")

# (扩展名, 文件名, 分辨率, 关闭用环境变量)
TARGETS = (("PDF", u"ArcMap成品图.pdf", 300, "CHART_NO_PDF"),
           ("TIFF", u"ArcMap成品图.tif", 300, "CHART_NO_TIF"),
           ("PNG", u"ArcMap成品图.png", 300, "CHART_NO_PNG"))


def log(m):
    if isinstance(m, str):
        m = m.decode("utf-8", "replace")
    print((u"[exp] " + m).encode("utf-8"))


def main():
    mxd = mapping.MapDocument(MXD)
    for ext, fn, res, off in TARGETS:
        if os.environ.get(off):
            log(u"跳过 " + fn + u"（" + off + u"=1）")
            continue
        out = os.path.join(PKG, fn)
        if os.path.exists(out):
            os.remove(out)
        if ext == "PDF":
            mapping.ExportToPDF(mxd, out, resolution=res)
        elif ext == "TIFF":
            mapping.ExportToTIFF(mxd, out, resolution=res)
        else:
            mapping.ExportToPNG(mxd, out, resolution=res)
        log(u"%s  %.2f MB" % (fn, os.path.getsize(out) / 1048576.0))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        tb = traceback.format_exc()
        if isinstance(tb, unicode):
            tb = tb.encode("utf-8")
        sys.stdout.write(tb)
        sys.exit(1)
