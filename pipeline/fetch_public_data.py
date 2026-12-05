# -*- coding: utf-8 -*-
"""
工作流阶段①: 公开数据获取
==========================
按 geospatial-data-pipeline 技能的管线模式: 获取 -> 缓存 -> 校验 -> 落盘

数据源:
  1. GEBCO 2020 水深网格 (OpenTopoData API)   -> data/gebco_grid.json
  2. OSM 海岸线/陆地 (Overpass API, 多镜像)    -> data/osm_coast.json
  3. OpenSeaMap 航标 (Overpass seamark:* 标签)  -> data/osm_seamarks.json (可空)

每个数据源均带本地缓存(data/cache/), 断网时使用缓存/内置回退数据, 保证流程可重复运行。
"""
import json
import math
import os
import sys
import time
import urllib.request
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config

UA = "nautical-chart-workflow/1.0 (research demo; contact: local user)"
STEP = 0.005          # GEBCO 采样步长(度), 约 550 m
BATCH = 100           # OpenTopoData 单次最多 100 点


def _http_post(url, data_dict, timeout=45, retries=3):
    """POST 表单, 带重试。"""
    body = urllib.parse.urlencode(data_dict).encode()
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, data=body, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8")
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 + 3 * i)
    raise RuntimeError(f"POST {url} 失败: {last}")


def _http_get(url, timeout=45, retries=3):
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8")
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 + 3 * i)
    raise RuntimeError(f"GET {url} 失败: {last}")


# ---------------------------------------------------------------- GEBCO
def _cache_valid(path):
    """缓存有效 = 存在 且 图幅与当前配置一致(换图幅自动失效)。"""
    if not os.path.exists(path):
        return False
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data.get("bbox") == config.BBOX
    except Exception:  # noqa: BLE001
        return False


def fetch_gebco_grid(force=False):
    """对图幅范围按 STEP 网格采样 GEBCO 水深(米, 负值为水深)。"""
    cache = os.path.join(config.CACHE_DIR, "gebco_grid.json")
    if not force and _cache_valid(cache):
        print("[GEBCO] 使用缓存", cache)
        with open(cache, encoding="utf-8") as f:
            return json.load(f)

    b = config.BBOX
    lats, lons = [], []
    lat = b["lat_min"]
    while lat <= b["lat_max"] + 1e-9:
        lats.append(round(lat, 5))
        lat += STEP
    lon = b["lon_min"]
    while lon <= b["lon_max"] + 1e-9:
        lons.append(round(lon, 5))
        lon += STEP

    pts = [(la, lo) for la in lats for lo in lons]
    print(f"[GEBCO] 采样 {len(pts)} 点 ({len(lats)}x{len(lons)}) ...")
    results = []
    for i in range(0, len(pts), BATCH):
        chunk = pts[i:i + BATCH]
        locs = "|".join(f"{la},{lo}" for la, lo in chunk)
        raw = _http_post(config.DATA_SOURCES["bathymetry"]["url"], {"locations": locs})
        js = json.loads(raw)
        assert js.get("status") == "OK", f"API 异常: {raw[:200]}"
        for r in js["results"]:
            results.append([r["location"]["lat"], r["location"]["lng"], r["elevation"]])
        print(f"  ... {min(i + BATCH, len(pts))}/{len(pts)}")
        time.sleep(1.1)   # 尊重公共 API 限速

    out = {
        "source": config.DATA_SOURCES["bathymetry"]["name"],
        "license": config.DATA_SOURCES["bathymetry"]["license"],
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "step_deg": STEP,
        "bbox": b,
        "points": results,
    }
    with open(cache, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False)
    print(f"[GEBCO] 完成, {len(results)} 点 -> {cache}")
    return out


# ---------------------------------------------------------------- Overpass
def _overpass_query(ql, mirrors=None):
    mirrors = mirrors or config.DATA_SOURCES["coastline"]["mirrors"]
    errs = []
    for m in mirrors:
        try:
            raw = _http_post(m, {"data": ql}, timeout=60, retries=2)
            if raw.lstrip().startswith("{"):
                return json.loads(raw)
            errs.append(f"{m}: {raw[:120]}")
        except Exception as e:  # noqa: BLE001
            errs.append(f"{m}: {e}")
    raise RuntimeError("所有 Overpass 镜像失败:\n" + "\n".join(errs))


def fetch_osm_coast(force=False):
    """海岸线(线) + 岛屿/陆地面。NaturalEarth 兜底由 build_features 处理。"""
    cache = os.path.join(config.CACHE_DIR, "osm_coast.json")
    if not force and _cache_valid(cache):
        print("[OSM] 使用缓存", cache)
        with open(cache, encoding="utf-8") as f:
            return json.load(f)

    b = config.BBOX
    bbox = f"{b['lat_min']},{b['lon_min']},{b['lat_max']},{b['lon_max']}"
    ql = f"""
[out:json][timeout:50];
(
  way["natural"="coastline"]({bbox});
  relation["natural"="coastline"]({bbox});
  way["natural"="land"]({bbox});
  relation["place"="island"]({bbox});
  way["place"="island"]({bbox});
);
out geom;
"""
    print("[OSM] 查询海岸线 ...")
    js = _overpass_query(ql)
    out = {
        "source": "OpenStreetMap via Overpass",
        "license": "© OpenStreetMap contributors (ODbL)",
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "bbox": b,
        "elements": js.get("elements", []),
    }
    with open(cache, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False)
    print(f"[OSM] 完成, {len(out['elements'])} 要素 -> {cache}")
    return out


def fetch_seamarks(force=False):
    """OpenSeaMap 航标(seamark:* 标签)。覆盖不到时返回空列表, 属正常情况。"""
    cache = os.path.join(config.CACHE_DIR, "osm_seamarks.json")
    if not force and _cache_valid(cache):
        print("[OpenSeaMap] 使用缓存", cache)
        with open(cache, encoding="utf-8") as f:
            return json.load(f)

    b = config.BBOX
    bbox = f"{b['lat_min']},{b['lon_min']},{b['lat_max']},{b['lon_max']}"
    ql = f"""
[out:json][timeout:50];
(
  node["seamark:type"]({bbox});
  way["seamark:type"]({bbox});
  relation["seamark:type"]({bbox});
);
out geom;
"""
    print("[OpenSeaMap] 查询航标 ...")
    try:
        js = _overpass_query(ql)
        elements = js.get("elements", [])
    except Exception as e:  # noqa: BLE001
        print(f"[OpenSeaMap] 查询失败({e})")
        if _cache_valid(cache):
            print("[OpenSeaMap] 使用上次有效缓存(同图幅)")
            with open(cache, encoding="utf-8") as f:
                return json.load(f)
        print("[OpenSeaMap] 以演示要素补充")
        elements = []
    out = {
        "source": "OpenSeaMap via Overpass",
        "license": "© OpenStreetMap contributors (ODbL)",
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "bbox": b,
        "elements": elements,
    }
    with open(cache, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False)
    print(f"[OpenSeaMap] {len(elements)} 航标 -> {cache}")
    return out


def fetch_pipelines(force=False):
    """越江/海底管线(man_made=cable|pipeline)。管线两侧为禁锚水域。"""
    cache = os.path.join(config.CACHE_DIR, "osm_pipelines.json")
    if not force and _cache_valid(cache):
        print("[OSM] 使用缓存", cache)
        with open(cache, encoding="utf-8") as f:
            return json.load(f)

    b = config.BBOX
    bbox = f"{b['lat_min']},{b['lon_min']},{b['lat_max']},{b['lon_max']}"
    ql = f"""
[out:json][timeout:50];
(
  way["man_made"~"cable|pipeline"]({bbox});
);
out geom tags;
"""
    print("[OSM] 查询越江/海底管线 ...")
    try:
        js = _overpass_query(ql)
        elements = js.get("elements", [])
    except Exception as e:  # noqa: BLE001
        print(f"[OSM] 管线查询失败({e}), 本图幅不绘禁锚区")
        elements = []
    out = {
        "source": "OpenStreetMap via Overpass (man_made=cable|pipeline)",
        "license": "© OpenStreetMap contributors (ODbL)",
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "bbox": b,
        "elements": elements,
    }
    with open(cache, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False)
    print(f"[OSM] 管线 {len(elements)} 条 -> {cache}")
    return out


if __name__ == "__main__":
    force = "--force" in sys.argv
    g = fetch_gebco_grid(force)
    c = fetch_osm_coast(force)
    s = fetch_seamarks(force)
    p = fetch_pipelines(force)
    print("\n=== 阶段①完成 ===")
    print(f"GEBCO 水深点 : {len(g['points'])}")
    print(f"OSM 岸线要素 : {len(c['elements'])}")
    print(f"OpenSeaMap   : {len(s['elements'])} 航标")
    print(f"越江管线     : {len(p['elements'])} 条")
