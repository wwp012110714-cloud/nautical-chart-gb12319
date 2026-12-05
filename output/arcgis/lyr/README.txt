此目录存放 ArcMap 图层文件(.lyr)符号模板。

一次性设置(约10分钟, 之后全自动):
1. 在 ArcMap 中运行 make_chart_arcmap.py 加载图层
2. 图层属性 -> 符号系统 -> 符号选择器 -> 编辑符号 -> 类型选"图片标记符号"
   -> 选择 symbols/ 下对应的 GB12319 符号 PNG
3. 右键图层 -> 另存为图层文件, 与 shp 图层同名(如 hazards.lyr)存到本目录
4. 以后运行脚本会自动 UpdateLayer 套用这些模板

详见 docs/06-ArcGIS联动指南.md
