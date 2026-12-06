# -*- coding: utf-8 -*-
"""图例清单: 只列出本图实际出现的符号(GB 12319 顺序)。

设计原则: 图例是"本图符号的说明", 不是符号库目录。某类要素在本图幅内
一个都没有时(例如实测数据里没有暗礁), 图例里就不该出现它。所有渲染端
(静态图/网页/ArcMap)统一调用本模块取清单, 避免三处各写一套而互相不一致。
"""

# 点状符号: (要素类型, 网页图标名, 图例文字)
POINT_SPEC = [
    ("rock_exposed", "ic_rock_exposed", "明礁(屿)"),
    ("rock_drying", "ic_rock_drying", "干出礁 · 干出高度(m)"),
    ("rock_awash", "ic_rock_awash", "适淹礁"),
    ("rock_covered", "ic_rock_covered", "暗礁 · 危险线内禁入"),
    ("wreck_dangerous", "ic_wreck_danger", "沉船(危险)"),
    ("wreck_known_depth", "ic_wreck_depth", "沉船(已知深度)"),
    ("wreck_superstructure", "ic_wreck_super", "沉船(干出)"),
    ("lighthouse", "ic_lighthouse", "灯塔 · 紫红为灯质"),
    ("beacon", "ic_beacon", "灯桩"),
    ("buoy_lateral", "ic_buoy_port|ic_buoy_star", "左红右绿侧面标"),
    ("beacon_special", "ic_buoy_special", "专用标"),
    ("virtual_aton", "ic_virtual", "AIS 虚拟航标"),
    ("seamark_other", "ic_anchor", "其他海图标志(OSM 未分类)"),
    ("wind_farm", "ic_wind", "风力涡轮机"),
]

# 线/面状符号: (要素类型, 样式键, 图例文字)
AREA_SPEC = [
    ("pipeline", "line-pipe", "海底管线"),
    ("deep_channel", "line-channel", "深水航道(示意)"),
    ("anchorage", "area-anchorage", "锚地界线"),
    ("shoal", "area-shoal", "浅滩 <5 m"),
    ("restricted_area", "area-restricted", "禁锚区(管线保护区)"),
]

# 线/面样式(网页与静态图共用同一组颜色)
AREA_STYLE = {
    "line-pipe": {"color": "#333333", "width": 2.0},
    "line-channel": {"color": "#B00080", "width": 1.8, "dash": (6, 2, 1.2, 2)},
    "area-anchorage": {"color": "#B00080", "width": 1.4, "dash": (3, 2)},
    "area-shoal": {"color": "#5A7A96", "width": 0.9, "dash": (1, 1.6)},
    "area-restricted": {"color": "#B00080", "width": 1.4, "dash": (2, 1.5)},
}


def present_types(feats):
    """从要素列表(或类型集合)取本图实际出现的类型。"""
    if isinstance(feats, (set, frozenset)):
        return set(feats)
    return {f.get("type") for f in feats if f.get("type")}


def point_items(types):
    return [(t, icon, label) for t, icon, label in POINT_SPEC if t in types]


def area_items(types):
    return [(t, style, label) for t, style, label in AREA_SPEC if t in types]


# ---------------------------------------------------------------- 网页图例
def web_rows(types, safety_depth):
    """返回 #legend 内的 HTML 行(点符号 + 线面符号 + 分层/等深线)。"""
    rows = []
    for _t, icon, label in point_items(types):
        imgs = "".join('<img data-icon="%s">' % i for i in icon.split("|"))
        rows.append('<div class="lg-row">%s<span>%s</span></div>' % (imgs, label))
    for _t, style, label in area_items(types):
        s = AREA_STYLE[style]
        if style.startswith("line-"):
            sw = ('<span class="lg-swatch" style="width:22px;height:%spx;'
                  'border-radius:2px;background:%s"></span>'
                  % (str(s["width"]).rstrip("0").rstrip("."), s["color"]))
        else:
            sw = ('<span class="lg-swatch" style="width:22px;height:8px;'
                  'border-radius:2px;border:1.4px dashed %s;background:transparent">'
                  '</span>' % s["color"])
        rows.append('<div class="lg-row">%s<span>%s</span></div>' % (sw, label))
    rows.append('<div class="lg-row"><span class="lg-swatch" '
                'style="background:#A9CFE4"></span><span>深度分层 0-2 / 2-5 / '
                '5-10 / 10-20 / &gt;20 m</span></div>')
    rows.append('<div class="lg-row"><span class="lg-swatch" style="background:'
                '#0050A0;width:22px;height:5px;border-radius:2px"></span>'
                '<span>安全等深线 %s m</span></div>' % safety_depth)
    return "\n  ".join(rows)
