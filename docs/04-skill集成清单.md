# 04 · Skill 集成清单（find-skills 工作记录）

> 按 find-skills 元技能的流程：`npx skills find <关键词>` 搜索 skills.sh 生态 →
> 按 **安装量 / 来源可信度 / 社区口碑** 验证 → 安装 → 嵌入工作流对应阶段。

## 1. 搜索过程

| 搜索关键词 | 命中数 | 结论 |
|---|---|---|
| `gis map cartography` | 19+ | 找到 MapLibre 官方制图技能、专题制图、符号设计等 |
| `geojson geospatial data visualization` | 19+ | geopandas 系列、地理数据管线 |
| `pdf report document export` | 14+ | 文档/报告设计类 |
| `svg icon symbol drawing` | 19+ | 图标/符号设计类（无海图专用） |
| `quality assurance validation checklist` | 19+ | 质量门/检查单类 |

> **重要结论：生态中没有现成的"海图/GB 12319"技能** —— 通用 GIS/制图技能负责"术"，
> 海图图式知识必须自研（这就是 `nautical-chart-gb12319` 技能的由来）。

## 2. 已安装并投入工作流的技能（推荐款，已验证）

| 技能 | 来源 / 安装量 | 可信度 | 在工作流中的位置 |
|---|---|---|---|
| **to-spec** | mattpocock / 88.8万 | ★★★★★ | 阶段⓪ 任务书：把对话合成为结构化制图规格（任务书字段设计） |
| **to-questionnaire** | mattpocock / 64.7万 | ★★★★★ | 阶段⓪ 任务书：需求模糊时把"说不清的"变成结构化问卷（任务书五问的设计方法） |

> 这两个技能**已随仓库内置**在 `.agents/skills/`（git 跟踪，克隆即得），无需重复安装。
> 它们带 `disable-model-invocation: true`（按命令手动调用型），因此任务书环节
> 把方法论精华**内联进了 nautical-chart-gb12319 技能**——即使宿主 agent 不扫描
> `.agents/skills/`，流程也完整。想全局跨项目用它们，再装到用户级技能目录即可（可选）。

| 技能 | 来源 / 安装量 | 可信度 | 在工作流中的位置 |
|---|---|---|---|
| **maplibre-cartography** | maplibre 官方 org / 798 | ★★★★★ 官方 | 阶段⑥ 网页海图：注记光晕规范（浅底图深字+白半透光晕）、图层顺序（底→陆→线→点→注记）、可读性检查 |
| **quality-gates** | hedera-dev / 700 | ★★★★ 高安装量 | 阶段④ 质检：分阶段质量门思想（FAIL 清零、WARN 复核）、检查脚本化 |
| **geopandas** | davila7/claude-code-templates / 412 | ★★★★ | 阶段② 要素构建：空间处理模式（拓扑、投影、叠加）作设计参考（实现用纯标准库，零依赖） |
| **geospatial-data-pipeline** | curiositech / 368 | ★★★ | 阶段①②：ETL 管线模式（获取→缓存→校验→落盘）、GeoJSON 优化 |

安装命令（可复现）：
```bash
npx skills add maplibre/maplibre-agent-skills@maplibre-cartography -y
npx skills add hedera-dev/hedera-skills@quality-gates -y
npx skills add davila7/claude-code-templates@geopandas -y
npx skills add curiositech/some_claude_skills@geospatial-data-pipeline -y
```
安装位置：`.agents/skills/`（项目级），`skills-lock.json` 已锁定版本哈希。

## 3. 候选清单（未安装，按需取用）

| 技能 | 安装量 | 点评 | 何时值得装 |
|---|---|---|---|
| dotnet/skills@collect-user-input | 4.9K | 微软官方，输入收集 | 需要表单式收集时（当前任务书问答已覆盖） |
| awslabs/...@amazon-location-service | 86/47 | 需 AWS 账号 | 已用 AWS 时替代自研地理编码 |
| lu1sdv/skillsmd@photon-geocoder | 6 | **量过低慎用** | 仅参考 |
| gnosis23/baidumap-skill@baidu-map-cli | 2 | 需百度密钥；国内地名强 | 国内地名编码不准时补充 |

> **地理编码（地名→图幅）经评估后自研**：候选技能全部 <100 安装或依赖付费账号，
> 按验证规则不装；`pipeline/new_chart.py` 内置 Nominatim + Photon 双源免费实现，
> 中外地名均可（实测"舟山 沈家门"直接命中）。

| 技能 | 安装量 | 点评 | 何时值得装 |
|---|---|---|---|
| openai/plugins@data-visualization | 93 | 来源可信(OpenAI) | 需要统计图表/专题图时 |
| jamditis/claude-skills-journalism@document-design | 276 | 排版设计强 | 图面整饰/图录排版不满意时 |
| mapbox/mcp-devkit-server@mapbox-cartography | 57 | Mapbox 官方 | 若改用 Mapbox GL |
| eyadsibai/ltk@geopandas · tondevrel/...@geopandas 等 | 68–90 | geopandas 换皮 | 已有 davila7 版, 不必重复 |
| terralabai/geoai-skills@cartography | 29 | 量偏低 | 观望 |
| ahmadibrahim4geo/...@gis-cartography-symbology | 3 | **量过低慎用** | 仅参考思路 |
| julian1897/geoscienceskills@thematic-map-cartography | 2 | **量过低慎用** | 仅参考思路 |
| svenja-dev/claude-code-skills@qa-checklist | 37 | 通用检查单 | 已有 quality-gates |
| nimrodfisher/...@analysis-qa-checklist | 278 | 数据分析 QA | 做数据分析报告时 |

## 4. 验证准则（find-skills 规范）

1. **安装量**：优先 1K+；<100 谨慎（本次最高的领域技能 798，属"官方来源"例外）
2. **来源**：官方（maplibre/openai/vercel-labs/anthropics）> 高安装量社区 > 小仓库
3. **交叉核对**：安装前读 SKILL.md 内容，确认与工作流需求对口（本次 4 个全部先读后装）
4. **安装后审查**：技能拥有完全代理权限，装前扫一遍指令内容（npx 安装时也会提示）

## 5. 自研技能：nautical-chart-gb12319

生态里没有海图技能 → 把整个工作流打包成技能（`skills/nautical-chart-gb12319/SKILL.md`），
任何 Agent 读取后即可执行六阶段流程。含：GB 12319 强制规则 8 条、质量门清单、
配置入口、合规红线、扩展点。这也是"工作流智能体"的可移植形态。

## 6. 装/不装的判断哲学

> 通用技能解决"怎么做图、怎么做管线、怎么把关"（术）；
> GB 12319 领域知识解决"海图应该长什么样"（道）。
> **术可借，道必须自己立** —— 后者正是这个工作流的核心资产。
