# -*- coding: utf-8 -*-
"""
工作流阶段⓪: 制图任务书 —— 先问清楚, 再动手画
================================================
没有任务书就不画图。本工具把"画什么地方、什么要求"变成结构化的
data/brief.json(制图任务书), config.py 会自动加载它, 全流程据此出图。

用法:
  python new_chart.py                            # 交互式问答(任务书清单)
  python new_chart.py --place "舟山 沈家门"       # 地名 -> 自动定图幅(地理编码)
  python new_chart.py --bbox 30.17,122.06,30.27,122.24 --title "XX港及附近水域"
  ...  加 --run 生成任务书后直接跑全流程

任务书五问(缺一不可, 模糊时按 to-questionnaire 方法追问):
  1. 在哪里?      地名或经纬度范围(南,西,北,东)
  2. 什么图?      港湾图/航道图/锚地图/海区概览图 -> 决定默认比例尺
  3. 多大船?      吃水 -> 安全水深(决定安全等深线与警示)
  4. 重点什么?    特殊要求: 重点关注的碍航物/航道/禁航区/要素
  5. 出什么?      静态图/动态网页/GeoJSON/ArcGIS 成图(默认全要)
"""
from __future__ import print_function

import argparse
import io
import json
import os
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

BRIEF_PATH = os.path.join(HERE, "..", "data", "brief.json")
UA = "nautical-chart-workflow/1.0 (chart brief)"

CHART_TYPES = {
    "港湾图": {"scale": 25000, "hint": "港口/码头/锚地, 要素最全"},
    "航道图": {"scale": 50000, "hint": "进出港航道, 强调水深与碍航物"},
    "锚地图": {"scale": 25000, "hint": "锚地与底质, 强调底质/避风"},
    "海区概览图": {"scale": 150000, "hint": "航线经过的大海区, 概略"},
}


# ================================================================ 地理编码
def geocode(place):
    """地名 -> 候选范围列表。Nominatim 优先, Photon 兜底; 免 API 密钥。"""
    cands = []
    q = urllib.parse.quote(place)
    try:
        url = ("https://nominatim.openstreetmap.org/search?format=json&limit=5"
               "&q=" + q)
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        data = json.load(urllib.request.urlopen(req, timeout=20))
        for d in data:
            # Nominatim boundingbox = [南lat, 北lat, 西lon, 东lon]
            s, n, w, e = [float(x) for x in d["boundingbox"]]
            cands.append({"name": d["display_name"],
                          "bbox": [s, w, n, e],   # 统一 [南,西,北,东]
                          "src": "Nominatim"})
    except Exception as e:  # noqa: BLE001
        print("  Nominatim 失败: " + str(e))
    if not cands:
        try:
            url = "https://photon.komoot.io/api/?limit=5&lang=zh&q=" + q
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            data = json.load(urllib.request.urlopen(req, timeout=20))
            for f in data.get("features", []):
                c1, c2 = f["geometry"]["coordinates"]
                ext = f.get("properties", {}).get("extent")
                if ext:
                    bb = [ext[1], ext[0], ext[3], ext[2]]
                else:
                    bb = [c2 - 0.05, c1 - 0.05, c2 + 0.05, c1 + 0.05]
                name = f["properties"].get("name", place)
                cands.append({"name": name, "bbox": bb, "src": "Photon"})
        except Exception as e:  # noqa: BLE001
            print("  Photon 失败: " + str(e))
    return cands


def ask(prompt, default=""):
    """交互式提问; 无终端(自动化/代理调用)时自动取默认值。"""
    if not sys.stdin.isatty():
        print(u"  " + prompt + u" -> " + (default or u"(自动跳过)"))
        return default
    s = input(prompt + (u" [%s]: " % default if default else ": "))
    return s.strip() or default


# ================================================================ 任务书
def collect_interactive(args):
    print(u"\n=== 制图任务书(阶段⓪) —— 先问清楚, 再动手画 ===\n")
    b = {}
    b["place"] = args.place or ask(u"1. 画哪里? 地名(如 舟山 沈家门)")
    if args.bbox:
        v = [float(x) for x in args.bbox.split(",")]
        b["bbox"] = {"lat_min": v[0], "lon_min": v[1],
                     "lat_max": v[2], "lon_max": v[3]}
    elif b["place"] and not args.no_geocode:
        print(u"  地理编码中(" + b["place"] + u") ...")
        cands = geocode(b["place"])
        if not cands:
            print(u"  未找到该地名。请手动输入范围: 南,西,北,东 (如 30.17,122.06,30.27,122.24)")
            v = [float(x) for x in ask(u"  范围").split(",")]
            b["bbox"] = {"lat_min": v[0], "lon_min": v[1],
                         "lat_max": v[2], "lon_max": v[3]}
        else:
            for i, c in enumerate(cands[:5]):
                print(u"  [%d] %s (%s)" % (i + 1, c["name"][:60], c["src"]))
            pick = ask(u"  选哪个(回车=1)", "1")
            bb = cands[int(pick) - 1]["bbox"]
            b["bbox"] = {"lat_min": bb[0], "lon_min": bb[1],
                         "lat_max": bb[2], "lon_max": bb[3]}
    else:
        v = [float(x) for x in ask(u"1. 范围 南,西,北,东").split(",")]
        b["bbox"] = {"lat_min": v[0], "lon_min": v[1],
                     "lat_max": v[2], "lon_max": v[3]}

    print(u"\n2. 什么图? " + u"  ".join(
        u"%s(%s)" % (k, v["hint"]) for k, v in CHART_TYPES.items()))
    b["chart_type"] = args.chart_type or ask(u"  图种", u"港湾图")
    default_scale = CHART_TYPES.get(b["chart_type"], {}).get("scale", 50000)
    b["scale_denom"] = int(args.scale or ask(
        u"  比例尺分母(1:____)", str(default_scale)))

    draft = args.draft or ask(u"3. 最大吃水(米, 决定安全水深)", "5")
    b["safety_depth_m"] = float(draft) + 0.5   # 留 0.5m 富余水深
    b["draft_m"] = float(draft)

    b["requirements"] = args.requirements or ask(
        u"4. 重点要求(如: 关注浅滩/航道/禁锚区; 可回车跳过)")
    outs = args.outputs or ask(u"5. 产出(静态,网页,geojson,arcgis 全要则回车)",
                               "static,web,geojson,arcgis")
    b["outputs"] = [x.strip() for x in outs.split(",") if x.strip()]
    b["include_demo_features"] = bool(args.demo_features)
    return b


def write_brief(b):
    b["brief_id"] = "GBW-" + time.strftime("%Y%m%d-%H%M")
    b["created_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    b.setdefault("title", (b.get("place") or "未命名海区") + u"及附近水域")
    b.setdefault("chart_no", b["brief_id"])
    b.setdefault("edition", u"第一版 " + time.strftime("%Y-%m"))
    b.setdefault("datum", {"sounding": u"理论最低潮面",
                           "height": u"1985国家高程基准"})
    os.makedirs(os.path.dirname(os.path.abspath(BRIEF_PATH)), exist_ok=True)
    with io.open(BRIEF_PATH, "w", encoding="utf-8") as f:
        json.dump(b, f, ensure_ascii=False, indent=2)
    print(u"\n任务书已生成: " + os.path.abspath(BRIEF_PATH))
    print(u"  图幅 %s | 图种 %s | 比例尺 1:%s | 安全水深 %.1fm(吃水 %.1fm)"
         % (b.get("place", ""), b.get("chart_type", ""),
            format(b["scale_denom"], ","), b["safety_depth_m"],
            b.get("draft_m", 0)))
    return b


def main():
    ap = argparse.ArgumentParser(description=u"制图任务书(阶段⓪)")
    ap.add_argument("--place", help=u"地名(自动地理编码定图幅)")
    ap.add_argument("--bbox", help=u"范围 南,西,北,东")
    ap.add_argument("--title", help=u"图名")
    ap.add_argument("--chart-type", choices=list(CHART_TYPES.keys()))
    ap.add_argument("--scale", help=u"比例尺分母")
    ap.add_argument("--draft", help=u"吃水(米)")
    ap.add_argument("--requirements", help=u"重点要求")
    ap.add_argument("--outputs", help=u"产出, 逗号分隔")
    ap.add_argument("--demo-features", action="store_true",
                    help=u"包含演示要素(仅演示图幅用)")
    ap.add_argument("--no-geocode", action="store_true")
    ap.add_argument("--run", action="store_true", help=u"生成后接着跑全流程")
    args = ap.parse_args()

    b = collect_interactive(args)
    if args.title:
        b["title"] = args.title
    write_brief(b)
    if args.run:
        print(u"\n>>> 按任务书执行全流程 ...")
        import subprocess
        subprocess.call([sys.executable,
                         os.path.join(HERE, "run_all.py")])


if __name__ == "__main__":
    main()
