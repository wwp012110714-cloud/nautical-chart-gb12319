# -*- coding: utf-8 -*-
"""mxd 数据源修复: 把断链图层重新指到 mxd 同级的 shp\\ 目录。

场景
----
交付文件夹被搬动、或打包时把 shp 放进了 `海图数据包\\shp` 多一层, 打开
mxd 会看到图框一片空白(10 个图层全部"数据源断开"), 但图名/图例/比例尺
还在。此时不必手工一个个"设置数据源":

    C:\\Python27\\ArcGIS10.8\\python.exe arcgis\\repair_mxd.py --mxd "D:\\交付\\03_ArcGIS成图\\海图工程.mxd"

脚本只做两件事: 找同级 shp\\ 下同名图层 -> replaceDataSource; 找不到的
图层原样保留并打印出来(不删图层、不改符号、不动版面)。
"""
from __future__ import print_function

import argparse
import glob
import os
import shutil

import arcpy


def find_shp(shp_dir, layer_name):
    """按图层名(去空格/下划线、忽略大小写)在 shp 目录里找同名数据集。"""
    key = layer_name.replace(" ", "").replace("_", "").lower()
    cands = glob.glob(os.path.join(shp_dir, "*.shp"))
    exact = [p for p in cands
             if os.path.splitext(os.path.basename(p))[0] == layer_name]
    if exact:
        return exact[0]
    for p in cands:
        stem = os.path.splitext(os.path.basename(p))[0]
        if stem.replace("_", "").lower() == key:
            return p
    return None


def load_name_map(mxd_dir):
    """制图建议.json 里的 图层名 -> gpkg_layer 映射(中文图层名靠它对上 shp)。"""
    import json
    p = os.path.join(mxd_dir, u"制图建议.json")
    if not os.path.exists(p):
        return {}
    try:
        with open(p, "rb") as f:
            data = json.load(f)
        return {l.get("name"): l.get("gpkg_layer") for l in data.get("layers", [])
                if l.get("name") and l.get("gpkg_layer")}
    except Exception:
        return {}


def resolve(lyr, cur, shp_dir, name_map):
    """按 原数据源文件名 -> 图层名 -> 制图建议映射 依次试探。"""
    tries = []
    if cur:
        tries.append(os.path.splitext(os.path.basename(cur))[0])
    tries.append(lyr.name)
    if name_map.get(lyr.name):
        tries.append(name_map[lyr.name])
    for t in tries:
        if t:
            got = find_shp(shp_dir, t)
            if got:
                return got
    return None


def main():
    ap = argparse.ArgumentParser(description="按同级 shp\\ 修复 mxd 图层数据源")
    ap.add_argument("--mxd", required=True, help="海图工程.mxd 路径")
    ap.add_argument("--shp-dir", default=None,
                    help="shp 目录, 默认取 mxd 同级的 shp\\")
    ap.add_argument("--no-backup", action="store_true", help="不生成 .bak 备份")
    args = ap.parse_args()

    mxd_path = os.path.abspath(args.mxd)
    if not os.path.exists(mxd_path):
        raise SystemExit("找不到 mxd: %s" % mxd_path)
    shp_dir = os.path.abspath(args.shp_dir or
                              os.path.join(os.path.dirname(mxd_path), "shp"))
    if not os.path.isdir(shp_dir):
        raise SystemExit("找不到 shp 目录: %s\n"
                         "mxd 必须与 shp\\ 同级; 请把整个交付文件夹一起拷贝, "
                         "不要把 shp 单独放到子目录里。" % shp_dir)

    if not args.no_backup:
        bak = mxd_path + ".bak"
        shutil.copy2(mxd_path, bak)
        print("[repair] 备份 -> %s" % bak)

    mxd = arcpy.mapping.MapDocument(mxd_path)
    fixed, broken = [], []
    name_map = load_name_map(os.path.dirname(mxd_path))
    lyr_files = glob.glob(os.path.join(os.path.dirname(mxd_path), "lyr", "*.lyr"))
    for lyr in arcpy.mapping.ListLayers(mxd):
        try:
            if lyr.isGroupLayer:
                continue
            cur = lyr.dataSource
        except Exception:
            cur = None
        if cur and arcpy.Exists(cur):
            continue
        name = lyr.name
        src = resolve(lyr, cur, shp_dir, name_map)
        if not src:
            broken.append(name)
            continue
        try:
            lyr.replaceDataSource(shp_dir, "SHAPEFILE_WORKSPACE", os.path.splitext(
                os.path.basename(src))[0], True)
            fixed.append(name)
        except Exception as e:
            broken.append("%s(%s)" % (name, e))

    # 图层文件(lyr)也顺带修一遍, 便于日后重复使用
    for lyr_path in lyr_files:
        try:
            l = arcpy.mapping.Layer(lyr_path)
            ds = l.dataSource
            if ds and arcpy.Exists(ds):
                continue
            src = resolve(l, ds, shp_dir, name_map)
            if src:
                l.replaceDataSource(shp_dir, "SHAPEFILE_WORKSPACE",
                                    os.path.splitext(os.path.basename(src))[0], True)
                l.save()
                fixed.append(os.path.basename(lyr_path))
        except Exception:
            pass

    mxd.save()

    still = []
    for lyr in arcpy.mapping.ListLayers(mxd):
        try:
            if not lyr.isGroupLayer and not arcpy.Exists(lyr.dataSource):
                still.append(lyr.name)
        except Exception:
            pass
    print("[repair] 已重连 %d 个: %s" % (len(fixed), ", ".join(fixed) or "无"))
    print("[repair] 仍断链 %d 个: %s" % (len(still), ", ".join(still) or "无"))
    if still:
        print("[repair] ✗ 仍有断链图层, 请确认 shp 目录内容与图层名是否对应")
        return 1
    print("[repair] ✓ 全部图层数据源可用")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
