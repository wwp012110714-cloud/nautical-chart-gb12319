# -*- coding: utf-8 -*-
"""
工作流阶段⑦: ArcGIS 智能制图(自动化调度)
==========================================
把 ArcMap 成图纳入流水线, `run_all.py` 一键跑到底:

  发现 ArcGIS 环境(Desktop 优先, Pro 备用)
    -> 按顺序跑四个阶段(顺序不能换, 原因见下表)
    -> PDF/TIFF/PNG + 海图工程.mxd

ArcMap 四个阶段(都在 arcgis/, 用 ArcGIS 自带 Python 2.7):

  | 阶段 | 脚本 | 做什么 |
  |---|---|---|
  | 1 | make_chart_arcmap_arcpy.py | 套 A1 空白模板 -> 图框 589x312mm @1:50000 -> 加 10 图层 -> 存 mxd |
  | 2 | apply_symbols_ao.py | ArcObjects 写 GB 12319 符号(填色/线型/图片图标)与注记 |
  | 3 | layout_ao.py | 自绘图廓/图名/资料表/图例/比例尺条/指北针 |
  | 4 | finalize_extent.py | 重钉图框 -> 存盘 -> 导出成品 |

为什么必须有阶段 4: ArcObjects 打开并保存文档会把数据框重置成"所有图层外包络"
(比例尺从 1:50000 漂到 1:70129), 必须在最后重新钉一遍再导出。

无 ArcGIS 的机器: 本阶段自动跳过(exit 2), 其余阶段不受影响。
退出码: 0=完成  2=跳过(环境/模板缺失)  1=失败
"""
import glob
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config

ROOT = config.ROOT
ARC_DIR = os.path.join(ROOT, "arcgis")

# ArcMap 四阶段, 顺序不可调换(阶段 2/3 会重置数据框范围, 故 4 必须最后)
STAGES = (
    ("make_chart_arcmap_arcpy.py", u"几何 / 严格比例尺 / 图层"),
    ("apply_symbols_ao.py", u"GB 12319 符号 + 注记(ArcObjects)"),
    ("layout_ao.py", u"图廓整饰(ArcObjects)"),
    ("finalize_extent.py", u"重钉图框 + 导出成品"),
)


def _registry_python_candidates():
    """从 Windows 注册表找 Python 2.7(ESRI 注册)与 ArcGIS Desktop 安装目录。"""
    out = []
    if os.name != "nt":
        return out
    try:
        import winreg
        for hive in (winreg.HKEY_LOCAL_MACHINE,):
            for sub in (r"SOFTWARE\Python\PythonCore\2.7\InstallPath",
                        r"SOFTWARE\Wow6432Node\Python\PythonCore\2.7\InstallPath"):
                try:
                    key = winreg.OpenKey(hive, sub)
                    val, _ = winreg.QueryValueEx(key, "")
                    out.append(os.path.join(val, "python.exe"))
                except Exception:
                    pass
            for sub in (r"SOFTWARE\ESRI\Desktop10.8",
                        r"SOFTWARE\ESRI\Desktop10.7",
                        r"SOFTWARE\ESRI\Desktop10.6",
                        r"SOFTWARE\Wow6432Node\ESRI\Desktop10.8",
                        r"SOFTWARE\Wow6432Node\ESRI\Desktop10.6"):
                try:
                    key = winreg.OpenKey(hive, sub)
                    val, _ = winreg.QueryValueEx(key, "InstallDir")
                    out += glob.glob(os.path.join(val, "..", "..",
                                                  "Python27*", "python.exe"))
                except Exception:
                    pass
    except Exception:
        pass
    return out


def _find_desktop_python():
    """寻找 ArcGIS Desktop(ArcMap) 的 Python 2.7。"""
    cands = [config.ARCGIS.get("desktop_python", ""),
             os.environ.get("ARCGIS_PYTHON", "")]
    cands += _registry_python_candidates()
    for base in (r"C:\Python27", r"C:\Program Files (x86)\ArcGIS",
                 r"C:\Program Files\ArcGIS"):
        cands += glob.glob(os.path.join(base, "*", "python.exe"))
        cands += glob.glob(os.path.join(base, "python.exe"))
    for c in cands:
        if c and os.path.exists(c):
            return c
    return None


def _find_pro_python():
    cands = [config.ARCGIS.get("pro_python", "")]
    for base in (r"C:\Program Files\ArcGIS\Pro\bin\Python\envs",
                 r"C:\Program Files\ArcGIS\Pro\bin\Python"):
        cands += glob.glob(os.path.join(base, "*", "python.exe"))
    for c in cands:
        if c and os.path.exists(c):
            return c
    return None


def _maybe_open(path):
    """成图后自动打开本地 ArcMap/Pro 展示成品(关联程序打开)。"""
    if not config.ARCGIS.get("open_after_done", True):
        return
    if not os.path.exists(path):
        return
    print("[ArcGIS] 自动打开本地 ArcMap 查看成品: " + path)
    try:
        if os.name == "nt":
            os.startfile(path)              # 由 .mxd/.aprx 关联程序打开
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception as e:  # noqa: BLE001
        print("  打开失败(可手动打开): " + str(e))


def _run(cmd, cwd):
    print("  $ " + " ".join(cmd))
    env = os.environ.copy()
    env.setdefault("PYTHONIOENCODING", "utf-8")
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, cwd=cwd, env=env)
    out, _ = p.communicate()
    text = out.decode("utf-8", "replace") if isinstance(out, bytes) else out
    for line in text.splitlines():
        if line.strip():
            print("  " + line)
    return p.returncode


def main():
    if not config.ARCGIS.get("enabled", True):
        print("[ArcGIS] 配置为禁用, 跳过")
        return 2

    # 导出开关由 export_mxd.py 读环境变量(arcpy 阶段脚本不吃命令行参数)
    if not config.ARCGIS.get("export_pdf", True):
        os.environ["CHART_NO_PDF"] = "1"
    if not config.ARCGIS.get("export_tiff", True):
        os.environ["CHART_NO_TIF"] = "1"

    # —— 路线A: ArcGIS Desktop(ArcMap) ——
    dpy = _find_desktop_python()
    if dpy:
        print("[ArcGIS] 调用本地 ArcMap 引擎(arcpy 2.7, 后台): " + dpy)
        for i, (script, what) in enumerate(STAGES, 1):
            print("[ArcGIS] 阶段 %d/%d  %s  —— %s"
                  % (i, len(STAGES), script, what))
            rc = _run([dpy, os.path.join(ARC_DIR, script)], ARC_DIR)
            if rc == 2:
                print("[ArcGIS] 缺 ISO A1 空白模板 mxd, 本阶段跳过")
                print("  模板在 ArcGIS 安装目录 MapTemplates 下, 也可用环境变量")
                print("  ARCGIS_A1_TEMPLATE=<...\\ISO A1 Landscape.mxd> 指定")
                return 2
            if rc != 0:
                print("[ArcGIS] 阶段 %d 失败(exit=%d), 中止; 上游阶段产物可复查"
                      % (i, rc))
                return 1
        mxd = os.path.join(config.OUTPUT_DIR, "arcgis", u"海图工程.mxd")
        if os.path.exists(mxd):
            _maybe_open(mxd)
        return 0

    # —— 路线B: ArcGIS Pro(备用) ——
    ppy = _find_pro_python()
    if ppy:
        print("[ArcGIS] 调用本地 ArcGIS Pro 引擎(arcpy, 后台): " + ppy)
        script = os.path.join(ARC_DIR, "make_chart_pro.py")
        flags = []
        if not config.ARCGIS.get("export_pdf", True):
            flags.append("--no-pdf")
        if not config.ARCGIS.get("export_tiff", True):
            flags.append("--no-tif")
        rc = _run([ppy, script, ROOT] + flags, ARC_DIR)
        if rc == 0:
            _maybe_open(os.path.join(config.OUTPUT_DIR, "arcgis",
                                     u"海图工程Pro.aprx"))
        return 0 if rc == 0 else 1

    print("[ArcGIS] 未发现 ArcGIS 环境(Desktop/Pro), 本阶段跳过")
    print("  需要在装有 ArcGIS 的 Windows 机器上运行; 或在 config.ARCGIS")
    print("  /环境变量 ARCGIS_PYTHON 中指定 Python 路径")
    return 2


if __name__ == "__main__":
    sys.exit(main())
