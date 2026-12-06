# -*- coding: utf-8 -*-
"""
工作流阶段⑤: 数据导出 (GeoJSON / ENC 预备)
==========================================
将统一要素模型导出为 OGC GeoJSON (EPSG:4326), 属性按 GB 12319-2022
要素分类编码组织 —— 可直接接入 GIS/制图系统, 亦为未来 S-57/S-101 ENC
转换提供结构化输入。

输出:
  output/chart_features.geojson  面/线/点要素(航标+演示要素+等深线+岸线)
  output/chart_soundings.geojson 水深点
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config

# GB 12319-2022 要素分类(以标准正文类别为准; 代码为工作流内部编码)
GB_CLASS = {
    "rock_exposed":       ("GB/航行障碍物/礁石/明礁", "ROCKS"),
    "rock_drying":        ("GB/航行障碍物/礁石/干出礁", "DRYRCK"),
    "rock_awash":         ("GB/航行障碍物/礁石/适淹礁", "AWASH"),
    "rock_covered":       ("GB/航行障碍物/礁石/暗礁", "UWTROC"),
    "wreck_dangerous":    ("GB/航行障碍物/沉船/危险沉船", "WRECKS"),
    "wreck_known_depth":  ("GB/航行障碍物/沉船/已知深度沉船", "WRECKS"),
    "wreck_superstructure": ("GB/航行障碍物/沉船/露出上层建筑", "WRECKS"),
    "lighthouse":         ("GB/助航标志/灯塔", "LIGHTS"),
    "beacon":             ("GB/助航标志/灯桩", "LIGHTS"),
    "buoy_lateral":       ("GB/助航标志/浮标/侧面标(GB 4696)", "BOYCAR"),
    "beacon_special":     ("GB/助航标志/立标/专用标(GB 4696)", "BOYSPP"),
    "virtual_aton":       ("GB/助航标志/虚拟航标(AIS)", "AISVAT"),
    "anchorage":          ("GB/港湾设施/锚地", "ACHARE"),
    "separation_zone":    ("GB/界限/分道通航制", "TSSLPT"),
    "wind_farm":          ("GB/近海设施/风力发电场(2022新增)", "WEDKLP"),
    "pipeline":           ("GB/近海设施/海底管线", "PIPARE"),
    "dredged_channel":    ("GB/航道/疏浚航道", "DWRUTE"),
    "restricted_area":    ("GB/界限/禁锚区", "RESARE"),
    "shoal":              ("GB/水文/浅滩范围(派生)", "SHOAL"),
    "deep_channel":       ("GB/航道/深水航道中轴(派生)", "DWRUTE"),
    "bottom_sample":      ("GB/水文/底质", "SBDATA"),
    "height_point":       ("GB/陆地地貌/高程点", "SPCTRL"),
}


def feat(f):
    gb_class, code = GB_CLASS.get(f["type"], ("GB/未分类", "UNCLASS"))
    props = {
        "gb_class": gb_class,
        "gb_symbol_code": code,
        "type": f["type"],
        "name": f.get("attrs", {}).get("name", ""),
        "source": f.get("source", ""),
        "confidence": f.get("confidence", ""),
        "data_quality": ("低精度示意, 不得用于航海"
                         if f.get("confidence") == "low" else
                         "公开数据, 非官方测绘"
                         if f.get("confidence") in ("medium", "demo") else ""),
        "attrs": f.get("attrs", {}),
    }
    g = f["geom"]
    if g["kind"] == "point":
        geom = {"type": "Point", "coordinates": g["coords"]}
    elif g["kind"] == "line":
        geom = {"type": "LineString", "coordinates": g["coords"]}
    else:
        ring = g["coords"] + [g["coords"][0]]
        geom = {"type": "Polygon", "coordinates": [ring]}
    return {"type": "Feature", "geometry": geom, "properties": props}


def main():
    model = json.load(open(os.path.join(config.DATA_DIR, "features.json"),
                           encoding="utf-8"))
    ch = config.CHART

    features = [feat(f) for f in model["aids"] + model.get("derived", [])
                + model["demo"]]
    for c in model["contours"]:
        for path in c["paths"]:
            features.append({
                "type": "Feature",
                "geometry": {"type": "LineString", "coordinates": path},
                "properties": {
                    "gb_class": "GB/水文/等深线",
                    "gb_symbol_code": "DEPCNT",
                    "type": "contour",
                    "attrs": {"level_m": c["level"],
                              "is_safety_contour":
                                  c["level"] == ch["safety_depth_m"]},
                    "source": "GEBCO 2020 派生",
                }})
    for r in model["rings"]:
        ring = r["ring"] + [r["ring"][0]]
        features.append({
            "type": "Feature",
            "geometry": {"type": "Polygon", "coordinates": [ring]},
            "properties": {
                "gb_class": "GB/海岸/岸线环",
                "gb_symbol_code": "COALNE",
                "type": "coast_ring",
                "attrs": {"kind": r["kind"]},
                "source": "©OpenStreetMap(ODbL)",
            }})

    fc = {"type": "FeatureCollection",
          "name": f"{ch['title']}_{ch['chart_no']}",
          "crs_note": ch["crs_note"],
          "datum": {"sounding": ch["sounding_datum"],
                    "height": ch["height_datum"]},
          "features": features}
    p1 = os.path.join(config.OUTPUT_DIR, "chart_features.geojson")
    json.dump(fc, open(p1, "w", encoding="utf-8"), ensure_ascii=False)

    snd_fc = {"type": "FeatureCollection", "name": "soundings",
              "datum": ch["sounding_datum"], "features": [
                  {"type": "Feature",
                   "geometry": {"type": "Point",
                                "coordinates": [s["lon"], s["lat"]]},
                   "properties": {"gb_class": "GB/水文/水深注记",
                                  "gb_symbol_code": "SOUNDG",
                                  "depth_m": s["depth"],
                                  "reliable": s["reliable"],
                                  "special": s.get("special", False),
                                  "source": "GEBCO 2020",
                                  "confidence": "low",
                                  "data_quality": "低精度示意, 不得用于航海"}}
                  for s in model["soundings"]]}
    p2 = os.path.join(config.OUTPUT_DIR, "chart_soundings.geojson")
    json.dump(snd_fc, open(p2, "w", encoding="utf-8"), ensure_ascii=False)

    print(f"[export] {len(features)} 要素 -> {p1}")
    print(f"[export] {len(snd_fc['features'])} 水深点 -> {p2}")


if __name__ == "__main__":
    main()
