# -*- coding: utf-8 -*-
"""
工作流阶段⑧: ArcGIS 智能制图(自动化调度)
==========================================
把 ArcGIS 成图纳入流水线, `run_all.py` 一键跑到底:

  发现 ArcGIS 环境(Desktop 优先, Pro 备用)
    -> 用 ArcGIS 的 Python 后台运行成图核心(arcpy)
    -> 数据包 + 制图决策书 -> 符号化/标注/图廓整饰 -> PDF/TIFF/mxd

无头自动化说明:
  - ArcMap(arcpy.mapping) 独立运行需要一个图廓模板 MXD(config.ARCGIS.template_mxd,
    一次制作, 永久复用, 见 docs/06 §5); 无模板时本阶段跳过并给出指引
  - 符号精调需一次性保存 .lyr 到 output/arcgis/lyr/(ArcMap 的 arcpy 限制),
    之后全自动套用
  - 未安装 ArcGIS 的机器: 本阶段自动跳过(exit 2), 其余阶段不受影响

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

    tpl = config.ARCGIS.get("template_mxd") or os.path.join(ARC_DIR,
                                                            "海图模板.mxd")
    flags = []
    if not config.ARCGIS.get("export_pdf", True):
        flags.append("--no-pdf")
    if not config.ARCGIS.get("export_tiff", True):
        flags.append("--no-tif")

    # —— 路线A: ArcGIS Desktop(ArcMap) ——
    dpy = _find_desktop_python()
    if dpy:
        if not os.path.exists(tpl):
            print("[ArcGIS] 警告: 缺图廓模板 MXD(" + tpl + ")")
            print("  ArcMap 的 arcpy 不能凭空创建版式元素, 需一次性制作模板:")
            print("  见 docs/06-ArcGIS联动指南.md §5; 本阶段跳过")
            return 2
        print("[ArcGIS] 调用本地 ArcMap 引擎(arcpy, 后台): " + dpy)
        script = os.path.join(ARC_DIR, "make_chart_arcmap.py")
        rc = _run([dpy, script, ROOT, "--template", tpl] + flags, ARC_DIR)
        if rc == 0:
            _maybe_open(os.path.join(config.OUTPUT_DIR, "arcgis",
                                     u"海图工程.mxd"))
        return 0 if rc == 0 else 1

    # —— 路线B: ArcGIS Pro(备用) ——
    ppy = _find_pro_python()
    if ppy:
        print("[ArcGIS] 调用本地 ArcGIS Pro 引擎(arcpy, 后台): " + ppy)
        script = os.path.join(ARC_DIR, "make_chart_pro.py")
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
