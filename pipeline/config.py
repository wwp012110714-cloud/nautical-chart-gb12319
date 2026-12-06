# -*- coding: utf-8 -*-
"""
GB 12319 海图制图工作流 —— 全局配置
====================================
所有制图参数集中在此，便于按图幅调整。
坐标系: WGS84 (与 CGCS2000 在航海用途上等同，见《中国沿海港口航道图改正通告》说明)
投影:   墨卡托 (Mercator) —— GB 12319 海图惯用投影，等角航线为直线
"""
import os

# ---------- 项目路径 ----------
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
CACHE_DIR = os.path.join(DATA_DIR, "cache")
OUTPUT_DIR = os.path.join(ROOT, "output")
# 字体解析: 本地完整字体优先(生僻字), 否则用仓库内置子集字体(GB2312 全集,
# 开箱即用, 中文注记不会变方块)
_FONT_CANDIDATES = [
    os.environ.get("CHART_FONT", ""),
    os.path.join(ROOT, ".fonts", "NotoSansSC-Regular.otf"),
    os.path.join(ROOT, "assets", "fonts", "NotoSansCJKsc-Chart.otf"),
]
FONT_PATH = next((p for p in _FONT_CANDIDATES if p and os.path.exists(p)), "")
for d in (DATA_DIR, CACHE_DIR, OUTPUT_DIR):
    os.makedirs(d, exist_ok=True)

# ---------- 阶段⓪ 制图任务书(data/brief.json) ----------
# 存在则覆盖下方默认图幅/图名/比例尺/安全水深 —— 先跑 new_chart.py 再出图
BRIEF = None
_brief_path = os.path.join(DATA_DIR, "brief.json")
if os.path.exists(_brief_path):
    import json as _json
    with open(_brief_path, encoding="utf-8") as _f:
        BRIEF = _json.load(_f)

# ---------- 图幅范围 (演示图幅: 舟山岱山海域 长涂港附近) ----------
# 注意: 海域真实, 水深/岸线为公开数据; 碍航物/航标为演示要素(模拟航保通告解析结果)
BBOX = {
    "lat_min": 30.170,
    "lat_max": 30.270,
    "lon_min": 122.060,
    "lon_max": 122.240,
}

# ---------- 图廓与比例尺 ----------
CHART = {
    "title": "岱山长涂港及附近水域",          # 图名
    "chart_no": "GBW-DEMO-001",               # 图号(演示)
    "edition": "第一版 2026-12",              # 版次
    "scale_denom": 50000,                     # 比例尺分母 1:50000
    "projection": "墨卡托",
    "crs_note": "2000国家大地坐标系(航海用途等同WGS-84)",
    "sounding_datum": "理论最低潮面",          # 深度基准 —— GB 12319 强制声明项
    "height_datum": "1985国家高程基准",        # 高程基准 —— GB 12319 强制声明项
    "unit": "米",
    "grid_interval_min": 2,                   # 经纬网间隔(分)
    "safety_depth_m": 5.0,                    # 安全等深线深度(依船吃水定)
    "chart_type": "港湾图",                    # 图种(任务书 chart_type, 用于图名一致性校验)
    "draft_m": None,                          # 设计船吃水(任务书给出时用于核安全水深)
}

# ---------- 磁要素 (演示值) ----------
MAGNETIC = {
    "variation": "磁差 4°30′西",              # 磁差
    "annual_change": "年差约 6′东",           # 年差
    "year": 2026,
}

# ---------- 潮信表 (演示值) ----------
TIDES = [
    ("平均高潮面", "3.8 m"),
    ("平均低潮面", "1.2 m"),
    ("平均海面", "2.5 m"),
    ("理论最低潮面", "0.0 m (深度基准)"),
]

# 任务书覆盖(没有任务书则用上方演示默认值: 岱山长涂港演示图幅)
DEMO_FEATURES_ENABLED = True
if BRIEF:
    BBOX.update(BRIEF.get("bbox", {}))
    for _k in ("title", "chart_no", "scale_denom", "safety_depth_m", "edition",
               "chart_type", "draft_m"):
        if BRIEF.get(_k) is not None:
            CHART[_k] = BRIEF[_k]
    DEMO_FEATURES_ENABLED = bool(BRIEF.get("include_demo_features", False))
    if BRIEF.get("place"):
        CHART["title"] = BRIEF.get("title") or (BRIEF["place"] + "及附近水域")

# ---------- GB 12319-2022 图式视觉规范 ----------
STYLE = {
    # 分层设色 (惯例: 越深越趋白, 陆地土黄, 干出滩浅绿)
    "tint_land":      "#F2E8D5",   # 陆地
    "tint_drying":    "#D5E8C8",   # 干出滩(深度基准面以上)
    "tint_0_2":       "#A9CFE4",   # 0-2 m
    "tint_2_5":       "#C3DDEE",   # 2-5 m
    "tint_5_10":      "#DAEAF3",   # 5-10 m
    "tint_10_20":     "#EDF4F8",   # 10-20 m
    "tint_deep":      "#FFFFFF",   # >20 m
    "coastline":      "#1A1A1A",   # 海岸线(平均大潮高潮线) 黑
    "contour":        "#9C6B3F",   # 等深线 棕
    "contour_safety": "#0050A0",   # 安全等深线
    "hazard":         "#B00000",   # 危险物/危险线
    "aid":            "#000000",   # 助航标志
    "label_sounding": "#14304A",   # 水深注记
    "label_note":     "#333333",   # 一般注记
    "magenta":        "#B00080",   # 建制/界线类要素
    "line_coast":     1.1,
    "line_contour":   0.7,
    "font":           "Noto Sans CJK SC",
}

# ---------- 底质缩写词表 (GB 12319 / IHO S-4 惯例) ----------
BOTTOM_TYPES = {
    "S": "沙", "M": "泥", "Gy": "粘土", "Si": "淤泥", "R": "岩",
    "St": "石", "Co": "珊瑚", "Sh": "贝", "Gr": "砾", "P": "卵石",
    "T": "粉沙", "Cb": "贝壳砂", "V": "火山岩",
}
BOTTOM_ADJECTIVES = {
    "f": "细", "m": "中", "c": "粗", "bk": "碎", "so": "软",
    "sf": "硬", "h": "坚硬", "gl": "砾状",
}

# ---------- ArcGIS 联动(阶段⑧) ----------
ARCGIS = {
    "enabled": True,
    # ArcGIS Desktop(ArcMap) 的 Python, 留空自动探测常见安装路径;
    # 也可写环境变量 ARCGIS_PYTHON 指定, 例如:
    #   C:\Python27\ArcGIS10.8\python.exe
    "desktop_python": "",
    # ArcGIS Pro 的 Python(备用), 例如:
    #   C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe
    "pro_python": "",
    # 图廓整饰模板 MXD(ArcMap 一键出图需要, 做法见 docs/06 §5); 留空则取
    # arcgis/海图模板.mxd
    "template_mxd": "",
    "export_pdf": True,
    "export_tiff": True,
    # 成图后自动打开本地 ArcMap 展示成品 .mxd(关联程序打开)
    "open_after_done": True,
}

# ---------- 公开数据源 ----------
DATA_SOURCES = {
    "bathymetry": {
        "name": "GEBCO 2020 (via OpenTopoData)",
        "url": "https://api.opentopodata.org/v1/gebco2020",
        "resolution": "15 arc-second (~450 m)",
        "license": "GEBCO: 公开, 需注明来源",
    },
    "coastline": {
        "name": "OpenStreetMap (via Overpass API)",
        "mirrors": [
            "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
            "https://overpass-api.de/api/interpreter",
            "https://overpass.kumi.systems/api/interpreter",
        ],
        "license": "OSM: ODbL, 需注明来源 ©OpenStreetMap contributors",
    },
    "seamarks": {
        "name": "OpenSeaMap (OSM seamark:* 标签)",
        "license": "© OpenStreetMap contributors (ODbL)",
        "note": "中国沿海覆盖稀疏, 缺失时由航保通告解析/演示要素补充",
    },
}
