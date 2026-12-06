# -*- coding: utf-8 -*-
"""
工作流阶段①: 公开数据获取
==========================
按 geospatial-data-pipeline 技能的管线模式: 获取 -> 缓存 -> 校验 -> 落盘

数据源:
  1. GEBCO 2020 水深网格 (OpenTopoData API)   -> data/gebco_grid.json
  2. OSM 海岸线/陆地 (Overpass API, 多镜像)    -> data/osm_coast.json
  3. OpenSeaMap 航标 (Overpass seamark:* 标签)  -> data/osm_seamarks.json (可空)
  4. 碍航物多路获取 (4 条轻量查询, 独立成败)   -> data/cache/osm_hazards.json
     覆盖: seamark:type=rock|wreck|obstruction、natural=rock|reef|shoal|bare_rock、
     man_made/historic=wreck、名称线索(礁/沉船)。台账随缓存落盘供 G21 披露。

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


_GOOD_MIRROR = None          # 记住上一个可用镜像, 后续查询先走它(省一次超时)


def _overpass_light(ql, timeout=35):
    """轻量单查询: 逐个镜像试一次, 记住可用镜像。

    为什么要单独一个函数: 碍航物查询原来混在"全部 seamark:*"那条大查询里,
    网关一超时整批返回空, 图上就"0 礁 0 沉船"。拆成多条小查询后,
    一条失败不影响其余, 失败也如实记进台账。
    """
    global _GOOD_MIRROR
    mirrors = list(config.DATA_SOURCES["coastline"]["mirrors"])
    if _GOOD_MIRROR in mirrors:
        mirrors.remove(_GOOD_MIRROR)
        mirrors.insert(0, _GOOD_MIRROR)
    last = None
    for m in mirrors:
        try:
            raw = _http_post(m, {"data": ql}, timeout=timeout, retries=1)
            if raw.lstrip().startswith("{"):
                _GOOD_MIRROR = m
                return json.loads(raw)
            last = RuntimeError("非 JSON 响应: " + raw[:100])
        except Exception as e:  # noqa: BLE001
            last = e
    raise RuntimeError(str(last))


# 碍航物获取的多路查询(每条都小, 单条超时不影响其余)
HAZARD_QUERIES = [
    ("seamark 礁/沉船/障碍物",
     '[out:json][timeout:40];'
     '(node["seamark:type"~"^(rock|wreck|obstruction)$"]({b});'
     'way["seamark:type"~"^(rock|wreck|obstruction)$"]({b});'
     'relation["seamark:type"~"^(rock|wreck|obstruction)$"]({b}););'
     'out center tags;'),
    ("natural 岩/礁/浅滩",
     '[out:json][timeout:40];'
     '(node["natural"~"^(rock|reef|bare_rock|shoal|stone|shingle)$"]({b});'
     'way["natural"~"^(rock|reef|bare_rock|shoal|stone|shingle)$"]({b}););'
     'out center tags;'),
    ("wreck 通用标签",
     '[out:json][timeout:40];'
     '(node["man_made"="wreck"]({b});way["man_made"="wreck"]({b});'
     'node["historic"="wreck"]({b});way["historic"="wreck"]({b}););'
     'out center tags;'),
    ("名称线索 礁/沉船",
     '[out:json][timeout:40];'
     '(node["name"~"礁|沉船|沉舟|沉没"]({b});'
     'way["name"~"礁|沉船|沉舟|沉没"]({b}););'
     'out center tags;'),
]


def fetch_hazards(force=False):
    """明礁/暗礁/沉船等多路获取 -> data/cache/osm_hazards.json。

    每条查询独立成败, 台账(queries)随缓存落盘, 供 G21 披露"哪条通道没拿到"。
    返回 {"elements": [...], "queries": [{id, label, ok, count, error}]}。
    """
    cache = os.path.join(config.CACHE_DIR, "osm_hazards.json")
    if not force and _cache_valid(cache):
        print("[碍航物] 使用缓存", cache)
        with open(cache, encoding="utf-8") as f:
            return json.load(f)

    b = config.BBOX
    bbox = f"{b['lat_min']},{b['lon_min']},{b['lat_max']},{b['lon_max']}"
    print(f"[碍航物] 多路查询 {len(HAZARD_QUERIES)} 条(礁石/沉船/障碍物/名称线索) ...")

    merged, queries, seen = [], [], set()
    for i, (label, tpl) in enumerate(HAZARD_QUERIES, 1):
        st = {"id": "Q%d" % i, "label": label, "ok": False, "count": 0,
              "error": ""}
        try:
            js = _overpass_light(tpl.format(b=bbox))
            els = js.get("elements") or []
            new = 0
            for e in els:
                key = (e.get("type"), e.get("id"))
                if key in seen:
                    continue
                seen.add(key)
                merged.append(e)
                new += 1
            st.update(ok=True, count=new)
            print(f"  {st['id']} {label}: {len(els)} 条(新增 {new})")
        except Exception as e:                       # noqa: BLE001
            st["error"] = type(e).__name__ + ": " + str(e)[:120]
            print(f"  {st['id']} {label}: 失败({st['error'][:70]})")
        queries.append(st)
        time.sleep(0.8)                              # 尊重公共 API 限速

    ok_n = sum(1 for q in queries if q["ok"])
    out = {
        "source": "OpenSeaMap/OSM via Overpass (多路拆分查询)",
        "license": "© OpenStreetMap contributors (ODbL)",
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "bbox": b,
        "queries": queries,
        "elements": merged,
    }
    # 全部失败且无缓存时不覆盖旧文件, 免得把上一版有效数据清空
    if ok_n == 0 and _cache_valid(cache):
        print("[碍航物] 本轮全部查询失败, 保留上次有效缓存")
        with open(cache, encoding="utf-8") as f:
            return json.load(f)
    with open(cache, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False)
    print(f"[碍航物] {ok_n}/{len(queries)} 条查询成功, 共 {len(merged)} 要素 "
          f"-> {cache}")
    return out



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
  node["natural"~"^(rock|reef)$"]({bbox});
  way["natural"~"^(rock|reef)$"]({bbox});
  node["man_made"="wreck"]({bbox});
  way["man_made"="wreck"]({bbox});
);
out geom;
"""
    print("[OpenSeaMap] 查询航标/礁石/沉船 ...")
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
    h = fetch_hazards(force)
    p = fetch_pipelines(force)
    print("\n=== 阶段①完成 ===")
    print(f"GEBCO 水深点 : {len(g['points'])}")
    print(f"OSM 岸线要素 : {len(c['elements'])}")
    print(f"OpenSeaMap   : {len(s['elements'])} 航标")
    ok_n = sum(1 for q in h.get("queries", []) if q.get("ok"))
    print(f"碍航物通道   : {ok_n}/{len(h.get('queries', []))} 成功, "
          f"{len(h['elements'])} 要素")
    for q in h.get("queries", []):
        print(f"   {'✓' if q['ok'] else '✗'} {q['id']} {q['label']}: "
              f"{q['count']} 条" + (f" ({q['error'][:50]})" if q["error"] else ""))
    print(f"越江管线     : {len(p['elements'])} 条")
