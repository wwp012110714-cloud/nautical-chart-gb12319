# -*- coding: utf-8 -*-
u"""
图框几何的唯一来源(ArcMap 版)
=============================
版面单位 = 毫米(A1 横 841x594)。所有脚本都从这里取尺寸, 不再各写一份。

- 固定图面 589x312 mm, 由 1:SCALE 反算地理范围, 保证严格比例尺;
- 中心经纬度默认读 output/arcgis/制图建议.json 的 chart.extent_wgs84
  (即任务书图幅中心), 换图幅不用改这里;
- 中心的墨卡托坐标交给 arcpy 投影, 不自己算(自算会偏 ~9.6km,
  因为 ArcGIS 的 Mercator 带椭球改正)。
"""
import io
import json
import os

import arcpy

def _scale_from_spec():
    u"""比例尺分母取自 data/spec.json(任务书编译), 换比例尺不用改代码。"""
    p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "data", "spec.json")
    try:
        with io.open(p, encoding="utf-8") as f:
            return float(json.load(f)["chart"]["scale_denom"])
    except Exception:
        return None


SCALE = _scale_from_spec() or 50000.0
PAGE_W, PAGE_H = 841.0, 594.0
MAP_L, MAP_B, MAP_W, MAP_H = 29.0, 160.0, 589.0, 312.0


def _center_from_spec():
    u"""任务书图幅中心; 无制图建议.json 时返回 None。"""
    p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "output", "arcgis", u"制图建议.json")
    try:
        b = json.load(io.open(p, encoding="utf-8"))["chart"]["extent_wgs84"]
        return 0.5 * (b[0] + b[2]), 0.5 * (b[1] + b[3])
    except Exception:
        return None


_c = _center_from_spec()
LON0, LAT0 = _c if _c else (121.615, 31.39)   # 兜底: 无任务书时用吴淞口


def frame_envelope(prj_path):
    u"""返回 (Extent, SpatialReference): 以 LON0/LAT0 为中心、589x312mm@1:SCALE 的范围。"""
    sr = arcpy.SpatialReference(prj_path)
    wgs = arcpy.SpatialReference(4326)
    c = arcpy.PointGeometry(arcpy.Point(LON0, LAT0), wgs).projectAs(sr).firstPoint
    hx = MAP_W / 1000.0 * SCALE / 2.0
    hy = MAP_H / 1000.0 * SCALE / 2.0
    return arcpy.Extent(c.X - hx, c.Y - hy, c.X + hx, c.Y + hy), sr


def apply_frame(df, prj_path):
    u"""把数据框钉到 (MAP_L, MAP_B) / (MAP_W x MAP_H) 并设为 1:SCALE。返回 Extent。"""
    env, sr = frame_envelope(prj_path)
    df.spatialReference = sr
    df.elementPositionX = MAP_L
    df.elementPositionY = MAP_B
    df.elementWidth = MAP_W
    df.elementHeight = MAP_H
    df.extent = env
    return env


def lonlat(env, prj_path):
    u"""图幅两角经纬度 -> (lon_min, lat_min, lon_max, lat_max)。"""
    sr = arcpy.SpatialReference(prj_path)
    wgs = arcpy.SpatialReference(4326)
    ll = arcpy.PointGeometry(arcpy.Point(env.XMin, env.YMin), sr).projectAs(wgs).firstPoint
    ur = arcpy.PointGeometry(arcpy.Point(env.XMax, env.YMax), sr).projectAs(wgs).firstPoint
    return ll.X, ll.Y, ur.X, ur.Y
