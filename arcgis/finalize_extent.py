# -*- coding: utf-8 -*-
u"""
ArcMap 第四阶段: 收尾定稿 + 导出
================================
为什么需要这一步: apply_symbols_ao.py / layout_ao.py 用 ArcObjects 打开并保存
文档后, ArcMap 会把数据框范围重置成"所有图层外包络"(比例尺漂到 1:70129)。
本脚本在它们之后重新钉一遍图框(589x312mm @1:50000), 存盘, 再导出成品,
保证交付的 PDF/TIF/PNG 与 .mxd 都是严格 1:50000。

用法: make_chart_arcmap_arcpy.py -> apply_symbols_ao.py -> layout_ao.py -> 本脚本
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
    print((u"[fin] " + m).encode("utf-8"))


def main():
    mxd = mapping.MapDocument(MXD)
    df = mapping.ListDataFrames(mxd)[0]
    b = df.extent
    log(u"进入时 scale=1:%.0f" % df.scale)

    env = chart_frame.apply_frame(df, PRJ)
    if abs(df.scale - chart_frame.SCALE) > 0.5:
        log(u"警告: 比例尺仍为 1:%.0f, 与目标 %.0f 不符" % (df.scale, chart_frame.SCALE))
    lo = chart_frame.lonlat(env, PRJ)
    log(u"钉图框 %.0f x %.0f mm @(%.0f,%.0f)  scale=1:%.0f"
        % (chart_frame.MAP_W, chart_frame.MAP_H, chart_frame.MAP_L,
           chart_frame.MAP_B, df.scale))
    log(u"图幅 %.4f~%.4f E / %.4f~%.4f N" % (lo[0], lo[2], lo[1], lo[3]))
    log(u"位移修正 X %.0f m Y %.0f m"
        % ((b.XMin + b.XMax) / 2.0 - (env.XMin + env.XMax) / 2.0,
           (b.YMin + b.YMax) / 2.0 - (env.YMin + env.YMax) / 2.0))
    # 交付要求: mxd 必须存相对路径, 否则换台机器/换个文件夹就整片空白
    try:
        mxd.relativePaths = True
    except Exception:
        log(u"警告: 无法设置相对路径存储, 交付时须保持目录结构一致")
    mxd.save()
    del mxd

    # 从同一份已存盘的文档导出, 保证成品与 .mxd 一致
    import export_mxd
    export_mxd.main()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        tb = traceback.format_exc()
        if isinstance(tb, unicode):
            tb = tb.encode("utf-8")
        sys.stdout.write(tb)
        sys.exit(1)
