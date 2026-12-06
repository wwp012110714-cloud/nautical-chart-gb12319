# -*- coding: utf-8 -*-
"""
GB 12319 海图制图工作流 —— 全局配置
====================================
所有制图参数集中在此，便于按图幅调整。
坐标系: WGS84 (与 CGCS2000 在航海用途上等同，见《中国沿海港口航道图改正通告》说明)
投影:   墨卡托 (Mercator) —— GB 12319 海图惯用投影，等角航线为直线
"""
import os
import sys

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

# ---------- 阶段⓪ 制图规格(单一真相源 data/spec.json) ----------
# brief.json -> spec.py 编译 -> spec.json; 所有渲染端只读 spec,
# 不再在 config / layout_ao / make_webmap 里各写一份图名图号。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spec as _spec

SPEC = _spec.load()
BRIEF = _spec.load_brief()

# 图幅范围 / 图廓参数均来自规格
BBOX = SPEC["bbox"]
CHART = SPEC["chart"]
DEMO_FEATURES_ENABLED = SPEC["include_demo_features"]
# 碍航物缺类时是否补"位置示意"(见 pipeline/hazards.py); 出版级可关, 关后缺类即 FAIL
HAZARD_FILL_SCHEMATIC = SPEC.get("hazard_schematic_fill", True)

# ---------- 磁要素 / 潮信表 (来自规格常量) ----------
MAGNETIC = SPEC["magnetic"]
TIDES = [tuple(x) for x in SPEC["tides"]]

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
