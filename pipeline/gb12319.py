# -*- coding: utf-8 -*-
"""
GB 12319-2022 图式引擎
======================
符号库 + 注记规则 + 图面视觉规范。所有符号按 GB 12319-2022《中国海图图式》的
图形特征做示意性简化实现(线画级), 输出为矢量图形; 正式出版须以标准原图为准。

约定:
  - 坐标: 经纬度(度); 投影后以"图上毫米"为符号尺寸单位(按比例尺换算)
  - 水深注记: 实测用斜体, 不可靠/采自旧资料用直体 —— GB 12319 注记规则
  - 干出高度: 数字下加横线
  - 灯质注记: 紫红色, 格式「节奏[颜色][组闪数]周期s 灯高m 射程M」
  - 危险线: 黑色点线圈
"""
import math

import numpy as np
from matplotlib.patches import (Circle, Ellipse, FancyArrow, Polygon,
                                Rectangle)
from matplotlib.path import Path
import matplotlib.patches as mpatches

# --------------------------------------------------------------- 单位换算
EARTH_M_PER_DEG = 111319.49
MAGENTA = "#B00080"
BLACK = "#1A1A1A"
HAZARD = "#B00000"


class ChartStyle:
    """携带比例尺/字体/毫米换算的绘图上下文。"""

    def __init__(self, scale_denom, lat_mid, font, colors):
        self.scale_denom = scale_denom
        self.lat_mid = lat_mid
        self.font = font
        self.colors = colors
        self.m_per_deg = EARTH_M_PER_DEG * math.cos(math.radians(lat_mid))

    def mm2deg(self, mm):
        """图上毫米 -> 经纬度度数(各向同性, 墨卡托等角)。"""
        return mm * self.scale_denom / 1000.0 / self.m_per_deg

    def pt(self, mm):
        """图上毫米 -> 磅(1mm ≈ 2.8346pt)。"""
        return mm * 2.8346


# --------------------------------------------------------------- 注记规则
def sounding_text(depth, reliable=True, special=False):
    """水深值格式化: 20m 内一位小数, 以外取整(GB 计量单位: 米)。"""
    d = float(depth)
    txt = f"{d:.1f}" if abs(d) < 20 else f"{d:.0f}"
    return txt


def sounding_label(ax, st, x, y, depth, reliable=True, special=False):
    """水深注记: 实测斜体, 不可靠直体; 特殊水深加点。"""
    txt = sounding_text(depth)
    if special:
        txt = "." + txt
    ax.text(x, y, txt, fontsize=st.pt(1.15), color=st.colors["label_sounding"],
            fontfamily=st.font, fontstyle="italic" if reliable else "normal",
            ha="center", va="center", zorder=21)


def drying_label(ax, st, x, y, height):
    """干出高度注记: 数字下加横线。"""
    txt = f"{float(height):.1f}"
    ax.text(x, y, txt, fontsize=st.pt(1.1), color=BLACK, fontfamily=st.font,
            ha="center", va="center", zorder=21,
            bbox=dict(facecolor="none", edgecolor="none", pad=0.3))
    w = st.mm2deg(len(txt) * 0.9)
    ax.plot([x - w / 2, x + w / 2], [y - st.mm2deg(1.4), y - st.mm2deg(1.4)],
            color=BLACK, lw=0.5, zorder=21)


def light_note(ax, st, x, y, character, period=None, height=None,
               range_=None, colour=None, extra=None):
    """
    灯质注记(紫红): 节奏+颜色+[组数]+周期s 灯高m 射程M
    示例: 闪(2)10s 87m 18M / 明暗红6s 12m 8M / Mo(A)12s 16m 5M
    """
    parts = [character]
    if colour and colour not in ("白", "W", "white"):
        parts.append(colour)
    if period:
        parts.append(f"{period}s")
    line1 = "".join(parts)
    line2 = " ".join(t for t in (
        f"{height}m" if height else None,
        f"{range_}M" if range_ else None) if t)
    lines = [line1] + ([line2] if line2 else []) + ([extra] if extra else [])
    ax.text(x, y, "\n".join(lines), fontsize=st.pt(1.05), color=MAGENTA,
            fontfamily=st.font, ha="left", va="bottom", zorder=22,
            linespacing=1.15)


def bottom_sample(ax, st, x, y, code):
    """底质注记: 如 soM(软泥) cS(粗沙) S/M(沙/泥 双层)。"""
    ax.text(x, y, code, fontsize=st.pt(1.0), color=BLACK, fontfamily=st.font,
            ha="center", va="center", zorder=20,
            bbox=dict(facecolor="white", edgecolor="none", alpha=0.55, pad=0.2))


def height_point(ax, st, x, y, h):
    """陆地高程点: 小三角 + 高程。"""
    s = st.mm2deg(1.1)
    ax.add_patch(Polygon([[x, y + s], [x - s, y - s * 0.7], [x + s, y - s * 0.7]],
                         closed=True, fc="none", ec=BLACK, lw=0.5, zorder=18))
    ax.text(x + s * 1.2, y - s * 0.2, f"{h:.0f}", fontsize=st.pt(0.95),
            color=BLACK, fontfamily=st.font, ha="left", va="center", zorder=18)


def danger_ring(ax, st, x, y, r_mm=2.2):
    """危险线: 黑色点线圈。"""
    r = st.mm2deg(r_mm)
    th = np.linspace(0, 2 * np.pi, 64)
    ax.plot(x + r * np.cos(th), y + r * np.sin(th), color=BLACK, lw=0.55,
            ls=(0, (1.2, 1.2)), zorder=19)


# --------------------------------------------------------------- 礁石符号
def rock_exposed(ax, st, x, y, height=None):
    """明礁(屿): 依比例封闭曲线; 不依比例 0.6mm 圆+短射线+高程。"""
    r = st.mm2deg(0.6)
    th = np.linspace(0, 2 * np.pi, 9)
    rr = r * (1 + 0.35 * np.cos(4 * th))
    ax.fill(x + rr * np.cos(th), y + rr * np.sin(th), color=BLACK, zorder=17)
    for a in (20, 110, 200, 290):
        a = math.radians(a)
        ax.plot([x + r * 1.5 * math.cos(a), x + r * 2.6 * math.cos(a)],
                [y + r * 1.5 * math.sin(a), y + r * 2.6 * math.sin(a)],
                color=BLACK, lw=0.5, zorder=17)
    if height is not None:
        height_point(ax, st, x + r * 3.2, y + r * 0.5, height)


def rock_drying(ax, st, x, y, drying_height):
    """干出礁: 米字星形 + 危险线 + 干出高度(下加横线)。"""
    r = st.mm2deg(0.8)
    for i in range(8):
        a = math.radians(i * 45)
        ax.plot([x, x + r * math.cos(a)], [y, y + r * math.sin(a)],
                color=BLACK, lw=0.7, zorder=17)
    ax.add_patch(Circle((x, y), st.mm2deg(0.28), fc=BLACK, ec="none", zorder=17))
    danger_ring(ax, st, x, y, 2.4)
    drying_label(ax, st, x + st.mm2deg(2.6), y, drying_height)


def rock_awash(ax, st, x, y):
    """适淹礁: 星形(无中心点)+短点 + 危险线。"""
    r = st.mm2deg(0.8)
    for i in range(8):
        a = math.radians(i * 45 + 22.5)
        ax.plot([x + r * 0.35 * math.cos(a), x + r * math.cos(a)],
                [y + r * 0.35 * math.sin(a), y + r * math.sin(a)],
                color=BLACK, lw=0.7, zorder=17)
    danger_ring(ax, st, x, y, 2.4)


def rock_covered(ax, st, x, y, depth=None, dangerous=True):
    """暗礁: 星号; 已知深度注深度; 可能危害航行加危险线。"""
    r = st.mm2deg(0.55)
    for i in range(3):
        a = math.radians(i * 60 + 30)
        ax.plot([x - r * math.cos(a), x + r * math.cos(a)],
                [y - r * math.sin(a), y + r * math.sin(a)],
                color=HAZARD, lw=0.8, zorder=17)
    if dangerous:
        danger_ring(ax, st, x, y, 2.4)
    if depth is not None:
        sounding_label(ax, st, x + st.mm2deg(2.6), y, depth, reliable=True)


# --------------------------------------------------------------- 沉船符号
def _hull(ax, st, x, y, w_mm=3.2, h_mm=1.2):
    w, h = st.mm2deg(w_mm), st.mm2deg(h_mm)
    th = np.linspace(0, 2 * np.pi, 48)
    ax.add_patch(Ellipse((x, y), w, h, fc="none", ec=BLACK, lw=0.75, zorder=17))


def wreck_dangerous(ax, st, x, y, wk_type="wk"):
    """沉船(危险/深度不明): 船形轮廓 + 危险线; 桅樯加短竖线。"""
    _hull(ax, st, x, y)
    for dx in (-1.6, 0, 1.6):
        ax.plot([x + st.mm2deg(dx), x + st.mm2deg(dx)],
                [y - st.mm2deg(1.6), y + st.mm2deg(1.6)], color=BLACK,
                lw=0.6, zorder=17)
    danger_ring(ax, st, x, y, 2.6)


def wreck_known_depth(ax, st, x, y, depth):
    """沉船(已知深度): 船形轮廓 + 竖线贯通 + 深度注记。"""
    _hull(ax, st, x, y)
    ax.plot([x, x], [y - st.mm2deg(1.6), y + st.mm2deg(1.6)], color=BLACK,
            lw=0.7, zorder=17)
    sounding_label(ax, st, x + st.mm2deg(2.8), y, depth)


def wreck_superstructure(ax, st, x, y, drying=None):
    """沉船(部分露出/干出): 船形填充 + 上层建筑短线 + 干出高度。"""
    _hull(ax, st, x, y)
    w, h = st.mm2deg(3.2), st.mm2deg(1.2)
    ax.add_patch(Ellipse((x, y), w * 0.96, h * 0.96, fc=BLACK, ec="none", zorder=17))
    ax.plot([x, x], [y, y + st.mm2deg(1.8)], color=BLACK, lw=0.8, zorder=17)
    if drying is not None:
        drying_label(ax, st, x + st.mm2deg(2.8), y, drying)


def wreck_hulk_visible(ax, st, x, y):
    """沉船(船体露出平均大潮高潮面): 黑色船形 + 桅杆。"""
    wreck_superstructure(ax, st, x, y, drying=None)


# --------------------------------------------------------------- 助航标志
def lighthouse(ax, st, x, y):
    """灯塔: 黑色塔形(圆+光芒)+塔基。"""
    r = st.mm2deg(0.75)
    ax.add_patch(Circle((x, y), r, fc=BLACK, ec="none", zorder=18))
    for i in range(8):
        a = math.radians(i * 45)
        ax.plot([x + r * 1.25 * math.cos(a), x + r * 2.1 * math.cos(a)],
                [y + r * 1.25 * math.sin(a), y + r * 2.1 * math.sin(a)],
                color=BLACK, lw=0.55, zorder=18)


def beacon(ax, st, x, y):
    """灯桩/立标: 小黑塔(圆点+基座短线)。"""
    r = st.mm2deg(0.42)
    ax.add_patch(Circle((x, y), r, fc=BLACK, ec="none", zorder=18))
    ax.plot([x - r * 1.9, x + r * 1.9], [y - r * 1.7, y - r * 1.7],
            color=BLACK, lw=0.6, zorder=18)


def buoy_lateral(ax, st, x, y, side="port", shape="pillar", colour="红"):
    """
    侧面标(GB 4696 / IALA-A): 左侧标红色罐形, 右侧标绿色锥形。
    """
    h = st.mm2deg(2.2)
    if side == "port":          # 左侧标 红罐
        ax.plot([x, x], [y - h, y], color=BLACK, lw=0.8, zorder=18)
        ax.add_patch(Rectangle((x - st.mm2deg(0.55), y), st.mm2deg(1.1),
                               st.mm2deg(1.3), fc="#D40000", ec=BLACK,
                               lw=0.5, zorder=18))
    else:                        # 右侧标 绿锥
        ax.plot([x, x], [y - h, y], color=BLACK, lw=0.8, zorder=18)
        ax.add_patch(Polygon([[x, y + st.mm2deg(1.5)],
                              [x - st.mm2deg(0.75), y],
                              [x + st.mm2deg(0.75), y]],
                             closed=True, fc="#00A650", ec=BLACK,
                             lw=0.5, zorder=18))


def buoy_isolated_danger(ax, st, x, y):
    """孤立危险物标: 顶标两黑球。"""
    h = st.mm2deg(2.2)
    ax.plot([x, x], [y - h, y], color=BLACK, lw=0.8, zorder=18)
    for dy in (0.5, 1.5):
        ax.add_patch(Circle((x, y + st.mm2deg(dy)), st.mm2deg(0.5),
                            fc=BLACK, ec="none", zorder=18))


def buoy_special(ax, st, x, y):
    """专用标: 黄色, 顶标黄色叉形(X)。"""
    h = st.mm2deg(2.2)
    ax.plot([x, x], [y - h, y], color=BLACK, lw=0.8, zorder=18)
    s = st.mm2deg(0.7)
    ax.plot([x - s, x + s], [y + s * 0.6, y + s * 1.9], color=BLACK, lw=1.0, zorder=18)
    ax.plot([x - s, x + s], [y + s * 1.9, y + s * 0.6], color=BLACK, lw=1.0, zorder=18)
    ax.add_patch(Circle((x, y + st.mm2deg(1.25)), st.mm2deg(0.35),
                        fc="#F2C300", ec="none", zorder=18))


def virtual_aton(ax, st, x, y):
    """虚拟航标(AIS): 紫红虚线圆 + 中心十字。"""
    r = st.mm2deg(1.3)
    th = np.linspace(0, 2 * np.pi, 48)
    ax.plot(x + r * np.cos(th), y + r * np.sin(th), color=MAGENTA, lw=0.8,
            ls=(0, (1.5, 1.2)), zorder=18)
    ax.plot([x - r * 0.5, x + r * 0.5], [y, y], color=MAGENTA, lw=0.8, zorder=18)
    ax.plot([x, x], [y - r * 0.5, y + r * 0.5], color=MAGENTA, lw=0.8, zorder=18)


# --------------------------------------------------------------- 其他要素
def wind_turbine(ax, st, x, y):
    """风力涡轮机(GB 12319-2022 新增): 三叶风车 + 塔。"""
    s = st.mm2deg(1.0)
    ax.plot([x, x], [y - s * 1.6, y], color=BLACK, lw=0.7, zorder=17)
    for i in range(3):
        a = math.radians(90 + i * 120)
        ax.plot([x, x + s * math.cos(a)], [y + s * math.sin(a) * 0.9, y],
                color=BLACK, lw=0.7, zorder=17)
    ax.add_patch(Circle((x, y), st.mm2deg(0.22), fc=BLACK, ec="none", zorder=17))


def anchor_symbol(ax, st, x, y):
    """锚(锚地/锚泊位)。"""
    s = st.mm2deg(1.2)
    ax.plot([x, x], [y - s, y + s], color=BLACK, lw=0.8, zorder=17)
    ax.plot([x - s * 0.8, x + s * 0.8], [y - s * 0.35, y - s * 0.35],
            color=BLACK, lw=0.8, zorder=17)
    th = np.linspace(200, 340, 24)
    ax.plot(x + s * 0.9 * np.cos(np.radians(th)), y - s * 0.15 + s * 0.9 * np.sin(np.radians(th)),
            color=BLACK, lw=0.8, zorder=17)


def pipeline_symbol(ax, st, x, y, angle_deg=0):
    """海底管线截面符号(示标)。"""
    s = st.mm2deg(1.1)
    ax.add_patch(Circle((x, y), s * 0.45, fc="none", ec=BLACK, lw=0.7, zorder=17))
    ax.plot([x - s, x + s], [y, y], color=BLACK, lw=0.7, zorder=17)


# --------------------------------------------------------------- 面状要素
def area_dashed(ax, st, xs, ys, color=MAGENTA, lw=0.8, ls=(0, (4, 2))):
    ax.plot(xs, ys, color=color, lw=lw, ls=ls, zorder=15)


def channel_edges(ax, st, xs, ys, xs2, ys2):
    """疏浚航道边线(双虚线)。"""
    ax.plot(xs, ys, color=BLACK, lw=0.7, ls=(0, (3, 2)), zorder=15)
    ax.plot(xs2, ys2, color=BLACK, lw=0.7, ls=(0, (3, 2)), zorder=15)


# --------------------------------------------------------------- 罗经花
def compass_rose(ax, st, x, y, r_mm, var_deg, var_display, annual, west=True):
    """
    罗经花(相位圈): 外圈真北(度数刻度), 内圈磁北(偏磁差)。
    """
    r = st.mm2deg(r_mm)
    for rad, lw in ((r, 0.7), (r * 0.86, 0.4), (r * 0.62, 0.6)):
        th = np.linspace(0, 2 * np.pi, 128)
        ax.plot(x + rad * np.cos(th), y + rad * np.sin(th), color=BLACK,
                lw=lw, zorder=30)
    for deg in range(0, 360, 5):
        a = math.radians(90 - deg)
        ln = r * (0.14 if deg % 30 == 0 else 0.07)
        ax.plot([x + (r - ln) * math.cos(a), x + r * math.cos(a)],
                [y + (r - ln) * math.sin(a), y + r * math.sin(a)],
                color=BLACK, lw=0.45, zorder=30)
        if deg % 30 == 0:
            ax.text(x + (r + st.mm2deg(1.4)) * math.cos(a),
                    y + (r + st.mm2deg(1.4)) * math.sin(a), f"{deg}",
                    fontsize=st.pt(0.8), color=BLACK, fontfamily=st.font,
                    ha="center", va="center", zorder=30)
    # 磁北方向: 磁差西 => 磁北偏真北之西(逆时针)
    mag = math.radians(90 - var_deg if west else 90 + var_deg)
    ax.annotate("", xy=(x + r * 0.62 * math.cos(mag), y + r * 0.62 * math.sin(mag)),
                xytext=(x, y),
                arrowprops=dict(arrowstyle="-|>", color=MAGENTA, lw=1.0,
                                mutation_scale=9), zorder=31)
    ax.text(x, y + r * 1.25, "真北", fontsize=st.pt(0.85), color=BLACK,
            fontfamily=st.font, ha="center", zorder=31)
    ax.text(x, y - r * 1.35, f"磁差{var_display} {annual}",
            fontsize=st.pt(0.85), color=MAGENTA, fontfamily=st.font,
            ha="center", zorder=31)


# --------------------------------------------------------------- 图例
def legend_item(ax, st, x_mm, y_mm, draw_fn, text, note=""):
    """图例条目: 左符号 + 右说明。返回下一个条目 y(毫米)。"""
    x0, y0 = ax.transData.transform((0, 0))
    inv = ax.transData.inverted()

    def mm2xy(xm, ym):
        px, py = ax.transData.transform((0, 0))
        fig = ax.figure
        # 以 axes 左下角为原点按毫米放置(通过数据换算)
        return None

    return None  # 图例由 render_chart 以轴坐标直接排版
