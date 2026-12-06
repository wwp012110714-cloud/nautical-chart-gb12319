# -*- coding: utf-8 -*-
"""交付打包: 一次性生成结构正确、数据源连通的交付文件夹。

为什么要有这个脚本
------------------
mxd 用**相对路径** `shp\\*.shp` 引用图层。手工复制时很容易把 shp 放进
`海图数据包\\shp` 这样多一层, 结果交付到别人机器上, mxd 一打开 10 个图层
全部断源、图框一片空白(G20 拦的就是这个)。

本脚本把"目录结构"固化在代码里, 打完包立刻自检(MD5 + G20), 不再靠手工。

用法
----
    python pipeline/package_delivery.py --dest "D:/交付/吴淞口港湾图"
    python pipeline/package_delivery.py --dest ... --no-images   # 不带 TIF 大图
"""
import argparse
import hashlib
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config
import gates_regression as gr


def md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def copy_into(src, dst_dir, rel=None):
    """复制文件/目录到 dst_dir, 返回目标路径列表。"""
    if not os.path.exists(src):
        return []
    os.makedirs(dst_dir, exist_ok=True)
    dst = os.path.join(dst_dir, rel or os.path.basename(src))
    if os.path.isdir(src):
        if os.path.isdir(dst):
            shutil.rmtree(dst)
        shutil.copytree(src, dst)
        return [dst]
    shutil.copy2(src, dst)
    return [dst]


def build(dest, with_images=True):
    out = config.OUTPUT_DIR
    no = config.CHART["chart_no"]
    title = config.CHART["title"]
    plan = []           # (源, 目标子目录, 目标名)

    static = os.path.join(dest, "01_静态海图")
    for ext in ("png", "svg", "pdf"):
        plan.append((os.path.join(out, f"海图_{no}.{ext}"), static, None))

    plan.append((os.path.join(out, "webmap.html"), os.path.join(dest, "02_动态网页"), None))

    arc = os.path.join(dest, "03_ArcGIS成图")
    for name in ("ArcMap成品图.png", "ArcMap成品图.pdf", "海图工程.mxd",
                 "制图建议.json", "_mercator.prj"):
        plan.append((os.path.join(out, "arcgis", name), arc, None))
    if with_images:
        plan.append((os.path.join(out, "arcgis", "ArcMap成品图.tif"), arc, None))
    # 数据包与 mxd 必须同级, 不能套一层 海图数据包/
    for name in ("shp", "lyr", "symbols", "symbols_bmp", "symbols_w",
                 "海图数据.gdb", "海图数据.gpkg"):
        plan.append((os.path.join(out, "arcgis", name), arc, None))

    data = os.path.join(dest, "04_数据与质检")
    for name in ("chart_features.geojson", "chart_soundings.geojson",
                 "质检报告.html", "qa_report.json"):
        plan.append((os.path.join(out, name), data, None))

    done, skipped = [], []
    for src, dst_dir, rel in plan:
        if copy_into(src, dst_dir, rel):
            done.append(os.path.join(dst_dir, rel or os.path.basename(src)))
        else:
            skipped.append(os.path.basename(src))
    return title, no, done, skipped


def write_readme(dest, title, no):
    ch = config.CHART
    txt = f"""{title}（图号 {no}）交付说明
{'=' * 46}

一、图幅与任务书
图名：{ch['title']}
图号：{ch['chart_no']}
比例尺：1:{ch['scale_denom']:,}
图种：{ch.get('chart_type') or '未声明'}
安全等深线：{ch['safety_depth_m']} m（按设计吃水加富余）
深度基准面：{ch['sounding_datum']}
高程基准面：{ch['height_datum']}
坐标系：{ch['crs_note']}

二、目录
01_静态海图      海图_{no}.png / .svg / .pdf
02_动态网页      webmap.html（单文件离线，双击即开）
03_ArcGIS成图    ArcMap成品图.png/.pdf/.tif、海图工程.mxd、shp/lyr/符号/gdb/gpkg、制图建议.json
04_数据与质检    chart_features.geojson、chart_soundings.geojson、质检报告.html、qa_report.json

三、ArcGIS 使用要点
海图工程.mxd 用相对路径引用同级的 shp\\ 目录，因此**整个 03_ArcGIS成图 文件夹
必须一起拷贝**，不能只拷 mxd。若目录被改动导致图层断源，可用：
    C:\\Python27\\ArcGIS10.8\\python.exe arcgis\\repair_mxd.py --mxd 海图工程.mxd
重新指向同级 shp\\。

四、合规
本成果为公开数据（GEBCO / ©OpenStreetMap ODbL / OpenSeaMap）驱动的
工作流演示产品，**不得用于航海**；正式出版须具备测绘资质并使用海道测量实测数据。
"""
    p = os.path.join(dest, "交付说明.txt")
    with open(p, "w", encoding="utf-8") as f:
        f.write(txt)
    return p


def verify(dest, done):
    """MD5 与源文件比对 + G20 交付包连通性。"""
    out = config.OUTPUT_DIR
    no = config.CHART["chart_no"]
    pairs = [
        (os.path.join(out, f"海图_{no}.png"), "01_静态海图", f"海图_{no}.png"),
        (os.path.join(out, "webmap.html"), "02_动态网页", "webmap.html"),
        (os.path.join(out, "arcgis", "ArcMap成品图.png"),
         "03_ArcGIS成图", "ArcMap成品图.png"),
        (os.path.join(out, "arcgis", "海图工程.mxd"),
         "03_ArcGIS成图", "海图工程.mxd"),
        (os.path.join(out, "chart_features.geojson"),
         "04_数据与质检", "chart_features.geojson"),
        (os.path.join(out, "质检报告.html"), "04_数据与质检", "质检报告.html"),
    ]
    bad = []
    for src, sub, name in pairs:
        dst = os.path.join(dest, sub, name)
        if not (os.path.exists(src) and os.path.exists(dst)):
            bad.append(f"缺文件 {sub}/{name}")
        elif md5(src) != md5(dst):
            bad.append(f"MD5 不一致 {sub}/{name}")

    got = {}

    def _add(cid, name, level, msg, detail=None):
        got[cid] = {"level": level, "msg": msg}
    gr.g20_delivery(_add, dest)
    if got["G20"]["level"] != "PASS":
        bad.append("G20 " + got["G20"]["msg"])
    return bad


def main():
    ap = argparse.ArgumentParser(description="生成结构正确的交付文件夹并自检")
    ap.add_argument("--dest", required=True, help="交付目录(不存在会自动创建)")
    ap.add_argument("--no-images", action="store_true", help="不复制 ArcMap 成品 TIF")
    args = ap.parse_args()

    dest = os.path.abspath(args.dest)
    if os.path.isdir(dest) and os.listdir(dest):
        print(f"[pkg] 目标目录非空, 覆盖其中同名文件: {dest}")
    os.makedirs(dest, exist_ok=True)

    title, no, done, skipped = build(dest, with_images=not args.no_images)
    readme = write_readme(dest, title, no)
    bad = verify(dest, done)

    size = 0
    for root, _dirs, files in os.walk(dest):
        size += sum(os.path.getsize(os.path.join(root, f)) for f in files)
    print(f"[pkg] {title}（{no}）-> {dest}")
    print(f"[pkg] 已复制 {len(done)} 项, 跳过 {len(skipped) or '无'}, "
          f"合计 {size / 1048576:.1f} MB")
    print(f"[pkg] 交付说明 -> {readme}")
    if bad:
        print("[pkg] ✗ 自检未通过:")
        for b in bad:
            print("   -", b)
        return 1
    print("[pkg] ✓ 自检通过: MD5 与源一致, mxd 数据源可解析")
    return 0


if __name__ == "__main__":
    sys.exit(main())
