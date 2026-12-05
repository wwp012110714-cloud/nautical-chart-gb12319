# -*- coding: utf-8 -*-
"""
GB12319 智能制图 Python 工具箱 (ArcMap 10.3+ / ArcGIS Desktop)
=============================================================
让"智能制图"直接发生在 ArcGIS 里: ArcToolbox 右键 → 添加工具箱 →
选本文件, 即得到两个工具:

  ① 一键智能制图   数据流水线(可选) + ArcMap 内成图 + 导出 PDF/TIFF
  ② 数据准备       仅运行流水线: 公开数据获取/建模/质检/生成制图决策书

依赖目录结构(整个项目文件夹拷贝到本机):
  <root>/pipeline/run_all.py        数据流水线(Python 3)
  <root>/arcgis/make_chart_arcmap.py 成图核心(arcpy.mapping)
  <root>/output/arcgis/             数据包(流水线自动生成)

兼容 Python 2.7(ArcMap) / Python 3。
"""
from __future__ import print_function

import os
import subprocess
import sys

import arcpy

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def _decode(b):
    if b is None:
        return u""
    if isinstance(b, str) and sys.version_info[0] == 2:
        return b.decode("utf-8", "replace")
    return b


def run_pipeline(root, python3, messages):
    """用外部 Python 3 运行数据流水线(subprocess)。"""
    script = os.path.join(root, "pipeline", "run_all.py")
    if not os.path.exists(script):
        raise arcpy.ExecuteError(u"未找到流水线: " + script)
    cmd = [python3, script]
    messages.AddMessage(u"[数据准备] 运行流水线: " + u" ".join(cmd))
    env = os.environ.copy()
    env.setdefault("PYTHONIOENCODING", "utf-8")
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, cwd=root, env=env)
    out, _ = p.communicate()
    for line in _decode(out).splitlines():
        if line.strip():
            messages.AddMessage(u"  " + line)
    if p.returncode != 0:
        raise arcpy.ExecuteError(u"流水线失败, 请查看上方日志")


class PrepareData(object):
    def __init__(self):
        self.label = u"数据准备(公开数据→建模→质检→制图决策书)"
        self.description = (
            u"运行智能制图工作流的数据流水线: 获取 GEBCO/OSM/OpenSeaMap 公开数据, "
            u"构建要素模型, 生成 GB12319 数据包与《制图建议.json》。")
        self.canRunInBackground = False

    def getParameterInfo(self):
        root = arcpy.Parameter(
            displayName=u"工作区(项目根目录, 含 pipeline/ 与 output/)",
            name="root", datatype="GPFolder", parameterType="Required",
            direction="Input")
        py3 = arcpy.Parameter(
            displayName=u"Python 3 可执行文件(如 C:\\Python311\\python.exe)",
            name="python3", datatype="GPString", parameterType="Required",
            direction="Input")
        py3.value = "python"
        return [root, py3]

    def execute(self, params, messages):
        run_pipeline(params[0].valueAsText, params[1].valueAsText, messages)
        messages.AddMessage(u"数据包就绪: output/arcgis/")


class SmartChart(object):
    def __init__(self):
        self.label = u"一键智能制图(数据→ArcMap成图→导出)"
        self.description = (
            u"在 ArcGIS 内直接完成智能制图: 可先跑数据流水线, 再按《制图建议》"
            u"自动加载图层/套用 GB12319 符号/标注/图廓整饰, 导出 PDF 与 TIFF。")
        self.canRunInBackground = False

    def getParameterInfo(self):
        root = arcpy.Parameter(
            displayName=u"工作区(项目根目录)",
            name="root", datatype="GPFolder", parameterType="Required",
            direction="Input")
        runfirst = arcpy.Parameter(
            displayName=u"先运行数据流水线(首次/换图幅时勾选)",
            name="run_pipeline", datatype="GPBoolean", parameterType="Optional",
            direction="Input")
        runfirst.value = False
        py3 = arcpy.Parameter(
            displayName=u"Python 3 可执行文件(流水线用)",
            name="python3", datatype="GPString", parameterType="Optional",
            direction="Input")
        py3.value = "python"
        template = arcpy.Parameter(
            displayName=u"图廓模板 MXD(可选, 含 {{占位符}})",
            name="template", datatype="DEMapDocument", parameterType="Optional",
            direction="Input")
        exp_pdf = arcpy.Parameter(
            displayName=u"导出 PDF",
            name="pdf", datatype="GPBoolean", parameterType="Optional",
            direction="Input")
        exp_pdf.value = True
        exp_tif = arcpy.Parameter(
            displayName=u"导出 TIFF(300dpi)",
            name="tif", datatype="GPBoolean", parameterType="Optional",
            direction="Input")
        exp_tif.value = True
        return [root, runfirst, py3, template, exp_pdf, exp_tif]

    def execute(self, params, messages):
        root = params[0].valueAsText
        if params[1].value:
            run_pipeline(root, params[2].valueAsText, messages)
        import make_chart_arcmap as core
        pdf = core.run(root=root,
                       template_mxd=params[3].valueAsText,
                       export_pdf=bool(params[4].value),
                       export_tiff=bool(params[5].value))
        messages.AddMessage(u"智能制图完成。")
        if pdf:
            messages.AddMessage(u"成品: " + pdf)


class Toolbox(object):
    def __init__(self):
        self.label = u"GB12319 智能制图"
        self.alias = "gb12319"
        self.tools = [SmartChart, PrepareData]
