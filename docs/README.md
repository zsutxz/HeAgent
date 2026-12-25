# 文档索引

本文档目录按架构、开发、测试、部署、设计、迁移和历史资料组织。代码事实以 `src/` 为准；
`_bmad-output/` 不是当前运行时配置——它是**根级台账 ＋ 历史归档**（活动缺口 `open-items.md`、状态总览
`epic-overview.md`、历史载体 `retrospective-all-cycles.md`，以及 `epics/`、`Goal-2-v6/`、`Goal-3/` 三代只读归档）。
当前规划区是 goal 树 `docs/<goal-id>/`，Epic/Story 状态的唯一写目标是其自带的 `docs/<goal-id>/tickets/`
（指针 `docs/current`；布局与守卫测试见 [架构总纲 §8.5](architecture/README.md#85-台账与规划产物布局)）。

## 按任务查找

| 任务 | 阅读入口 |
| --- | --- |
| 使用与排障 | [常见问题](guides/faq.md) · [错误索引](guides/errors.md) · [性能调优](guides/performance.md) · [沙箱机制](guides/sandbox.md) |
| 开发与测试 | [项目概览](development/project.md) · [测试与门禁](development/testing.md) · [API 参考](development/api.md) |
| AI 编程助手协作 | [任务与票据管理](development/agents/issue-tracker.md) · [任务分类标签](development/agents/triage-labels.md) · [项目术语与架构决策](development/agents/domain.md) |
| 了解产品目标 | [产品设计](design/design.md) · [产品路线图](design/roadmap.md) |
| 了解系统实现 | [总体架构](architecture/README.md) · [术语表](GLOSSARY.md) |

## 当前事实

| 分类 | 入口 | 维护责任与更新触发 |
| --- | --- | --- |
| 架构 | [架构总纲](architecture/README.md)：定位 / 数据流 / 模块 DAG / 各模块职责与边界 / 安全口径 / 技术规范 | 模块变更提交者同步依赖、边界与运行行为 |
| 机制细节分册 | [模块索引](architecture/README.md#七模块索引)：按 `4.x` 编号迁出的实现事实（子模块表、参数与默认值、逐 kind 发射点、判据） | 改对应机制时同步该页；架构与安全立场仍回 架构总纲 |
| 术语表 | [GLOSSARY.md](GLOSSARY.md)：项目术语的概念定义与「避免使用」的同义词，不含实现细节 | 新术语敲定时补定义；实现事实仍归 架构总纲 与 architecture/ |
| 使用与开发 | [README](../README.md) | 命令、依赖、扩展、运维或发版步骤变更时更新 |
| 编码代理协作 | [CLAUDE.md](../CLAUDE.md) | 代理操作约束、票据或提交规则变更时更新 |
| 测试 | [testing.md](development/testing.md)（门禁红了的怎么分诊）、[质量门禁脚本](../scripts/quality_gate.py) | 各阶段实施者验证命令、结果、限制和待办 |
| 部署 | [部署说明](../deploy/README.md) | 部署变更提交者同步环境前提并在 4 种部署姿态里核对监听身份 |
| 产品设计 | [design.md](design/design.md) | 产品需求变更提交者同步目标与非目标 |
| 使用问答 | [faq.md](guides/faq.md) | 常见问题提交者补充问答与命令；机制细节归 architecture/，架构与边界归 架构总纲 |
| 错误索引 | [errors.md](guides/errors.md) | 新增/改名错误码与常见报错时同步四张表；码的权威口径仍归 [architecture/network.md](architecture/network.md) 4.16 |
| 性能调优 | [performance.md](guides/performance.md) | 基准/阈值/常用开关变更时同步方法、瓶颈与推荐值 |
| 迁移与历史 | [迭代历程](iteration/cycles.md)（§3.3 架构沿革与参考来源） | 实施者在修改边界前核验兼容性与迁移测试；架构变更提交者追加事实和来源 |
| 外部资料 | 新闻归档 `news/news/news.md`（`news/` 与 `docs/news.md` 均已 gitignore，属本地运行时产物，克隆后不存在，故不写成链接） | 资料提交者保留采集日期与来源，不作为项目实现依据 |
| 待办池 | 仓库根 `todo/todo.md`（唯一手工入口，单一状态表）/ `todo/solutions/`（`T-<编号>_<主题名>` 命名的细化 + 方案 + 已完成记录，手写可改面） | 随手记的待办追加进 `todo/todo.md` 表末；整理模式**手工触发、不挂 cron**，默认**只判状态并保存、不给方案**（2026-12-06 用户裁定）；`solutions/` 主题文档只在用户明确要求时写（**先写 `## 细化（六项）` 再写方案**，无独立 refined 文件），判「不做」须给证据路径 |
| 观测 | [事件契约](architecture/events.md) | 事件字段/发射点变更提交者同步逐 kind 表与黄金测试 |
| API 参考 | [api.md](development/api.md)（12 个核心包的 docstring 自动生成：每包一条 `::: heagent.<包>` + `show_submodules`） | 包内新增模块不用改；**新增/删除一级核心包**要同步 `:::` 指令与页首索引表（判据 `tests/test_api_docs_pages.py`） |
| 性能 | [性能基准](#性能基准) | 基准/阈值入口随测试基建变更更新 |

维护责任按变更角色定义，不虚构个人负责人。专题中的日期是分析或采集时间，不代表持续更新承诺。

- [常见问题](guides/faq.md)：配置 / 使用 / 故障排查三栏问答；答案首句给结论、随后给命令，机制细节回指 架构总纲。
- [错误信息索引](guides/errors.md)：传输层 37 码 + 框架 29 异常 + CLI 常见报错的「码 → 原因 → 修法」索引，附关键词跳转表。
- [性能调优指南](guides/performance.md)：三层分析方法、常见瓶颈判据、常用开关的推荐值与代价、benchmark 验证闭环。
- [部署说明](../deploy/README.md)：部署资产的真实适用范围和限制，含 `local` / `lan` / `external` 三种监听姿态与各自代价。
- `/goal` 声明式工作流契约：`he-goal` 技能包的 `workflow.md`；`/loop`：系统 `loop` 技能包的 `SKILL.md`、`workflow.md` 与 `references/`（两包均由技能库提供，不随本仓库分发）。
- [「沙箱机制」专题](guides/sandbox.md)：`CommandRunner` 四档后端、端到端调用链、会话层，以及 `container` 档（2026-10-21）相对旧形态的变化。
- [全库审查报告](audit/audit-2026-12-06.md)（2026-12-06：变更加权 7 片；文档漂移已全部同步，代码 37 条中 33 条已修、4 条裁定不动——含 12-07 复审的 7 条）；[上一次](audit/audit-2026-11-27.md)（2026-11-27：10 分片 104 findings；后续全库审查报告落 `docs/audit/audit-<日期>.md`）。

## 推荐阅读路径

1. 先读本索引了解文档职责和权威顺序。
2. 再读 [`design/design.md`](design/design.md) 了解项目定位、目标和非目标。
3. 查阅架构总纲中的数据流、模块依赖和安全边界，再按第七节的模块索引深入阅读。

## 快速定位

| 想了解什么 | 阅读位置 |
| --- | --- |
| LLM、工具和 Agent 如何串起来 | 架构总纲第二节和第四节 |
| 策略、审批、ledger、沙箱 | [`architecture/engine.md`](architecture/engine.md) |
| 沙箱到底怎么跑 / 命令有没有被隔离 | [「沙箱机制」专题](guides/sandbox.md)（调用链、四档后端、`container` 档前提） |
| Epic/Story 如何由 Markdown 驱动 | [Goal 工作流](architecture/goal.md) 与 `loop` 技能包的 `workflow.md` |
| 事件流 / rollout 字段含义 | [`architecture/events.md`](architecture/events.md) 的 4.15（字段表 / 逐 kind 发射点）；契约边界见 [架构总纲](architecture/README.md) 4.15 |
| 网页入口 / 写浏览器端 / HTTP API | [README「HTTP 网页入口」](../README.md) 与 [`architecture/network.md`](architecture/network.md) 的 4.16（SSE 重连 / 同源防线 / 限额 / 观测） |
| 网页控制台：多项目 / 会话 / 配置面板与写入 | [`architecture/network.md`](architecture/network.md) 的 4.17（工作区模型 / 项目注册表 / 会话持久化 / 四层配置来源 / 写通道 10 步 / 生效语义 / 安全立场与已知缺口） |
| 如何新增 provider / tool / 技能包 | [README 扩展点](../README.md#扩展点) |
| GUI 如何连接 AgentLoop | [GUI 集成方案](../_bmad-output/epics/epic-25-28-GUI界面周期/gui-plan.md) 与 `src/heagent/gui/` |
| 历史为什么这样演进 | [`iteration/cycles.md`](iteration/cycles.md) 与 [`_bmad-output/`](../_bmad-output/README.md) |

## 设计与维护

- [设计说明](design/design.md)：项目定位、设计动机、非目标和成熟度判断。
- [迭代指南](iteration/index.md)：如何继续迭代；已完成周期的历程与架构沿革见 [迭代历程](iteration/cycles.md)。
- [质量门禁脚本](../scripts/quality_gate.py)：冒烟、回归与覆盖率、lint、format 和类型检查的执行入口。
- [文档站点构建](../scripts/build_docs.py)：`python scripts/build_docs.py` 一条命令跑 `mkdocs build --strict`（产物落 `.heagent/tmp/mkdocs-site`，页脚版本取自 `heagent.__version__`）；`development/api.md` 的 API 参考由 `mkdocstrings` 从 docstring 生成（构建期依赖：`pip install mkdocs "mkdocstrings[python]"`）。
- [claude-updater/](claude-updater/)：外部工具更新的摘录归档（Claude 更新摘要）。参考资料，不参与「权威规则」的优先级。

## 性能基准

> 判读口径、常见瓶颈与常用开关的推荐值见 [性能调优指南](guides/performance.md)；本节只给命令。

基准用例不进默认回归（`pyproject.toml` 的 `addopts` 已 deselect `benchmark` 标记），要显式运行：

```bash
# 跑一遍看数字
python -m pytest -m benchmark -q

# 入库基线 → 后续与它对比做阈值检查（超出即失败：数量级守护）
python -m pytest -m benchmark -q --benchmark-autosave --benchmark-storage=./benchmark-data
python -m pytest -m benchmark -q --benchmark-storage=./benchmark-data --benchmark-compare=0001 --benchmark-compare-fail=min:50%
```

`--benchmark-autosave` / `--benchmark-storage` / `--benchmark-compare` 都是**命令行选项**（pytest-benchmark 不从 `pyproject.toml` 读基准设置），因此入库与阈值检查都要显式传参；基线目录 `./benchmark-data/` 是本地产物，已在 `.gitignore`。

## 规划归档

- [`_bmad-output/README.md`](../_bmad-output/README.md)：Epic、Story、spec、retrospective 和 patch 的归档导航。
- [`_bmad-output/`](../_bmad-output/README.md)：根级台账（活动缺口、状态总览、历史载体）与三代归档导航；v6 的 `sprint-status.yaml` 已归档到 [`Goal-2-v6/`](../_bmad-output/Goal-2-v6/) 根（2026-11-20 自 archive-v6/ 上移；只读历史，不再是状态真源）。当前票树见 `docs/current` 指向的 goal 目录。
- [GUI 集成方案](../_bmad-output/epics/epic-25-28-GUI界面周期/gui-plan.md)：GUI 设计与实现对照（随 Epic 25-28 收口）。
- [BMad 设计记录](../_bmad-output/epics/epic-47-声明式BMad敏捷工作流周期/bmad-heagent-plan.md)：工作流设计的历史背景和当前实现指针；不作为待办清单。

## 权威规则

1. 运行行为：`src/`。
2. 配置默认值和 CLI 入口：`src/heagent/config/__init__.py`、`src/heagent/cli/console.py`、`pyproject.toml`。
3. 当前工作流：`/goal` 见 `he-goal` 技能包的 `workflow.md`（v6 口径）；`/loop` 见系统 `loop` 技能包的 `SKILL.md`、`workflow.md` 与 `references/`（票树位于 goal 目录的 `tickets/`，指针为 `docs/current`）。
4. 设计和历史说明：本目录与 `_bmad-output/`，不得覆盖前三项。

新增或变更功能时，先更新对应的当前事实文档；历史规划只追加证据，不回写成“当前实现”。

