# G7 系统集成验收 · 2026-12-22

## 评审发现

验收基线 `cce32cb5`。构建前 `python .heagent/skills/bmad-agent-po/scripts/tickets.py status docs/g7-multi-project` 返回 9 条 built，无 blocked、unknown 或票树冲突。四份三审报告逐项有处置，四份回顾均未闭合 0。brief 无延期条目，无未决 Critical。手机按最新范围核清单。Linux 下未补 Windows 实机证据。

## 质量门禁

从仓库根目录运行，设置 `export PYTHONPATH="$PWD/src" PYTHONDONTWRITEBYTECODE=1`。以下子集与全量有重叠。

| 命令 | 观察 |
|---|---|
| `python -m pytest -q -p no:cacheprovider --tb=short` | 7000 通过、73 跳过、31 未选、1 预期失败、1 条 Starlette 弃用警告 |
| `mkdocs build --strict --site-dir "$PWD/.heagent/tmp/g7-multi-project/08/site"` | 严格文档构建通过 |
| `python -m ruff check --no-cache src tests scripts examples` | 通过 |
| `python -m ruff format --check --no-cache src tests scripts examples` | 638 个文件通过 |
| `python -m mypy --cache-dir=/dev/null src` | 257 个源文件通过 |
| `python -m bandit -q -r src -ll` | 退出 0，含 nosec 警告 |

[运行时](../tickets/e90-project-runtime/E90-project-runtime-integration-report.md) 225 通过。[手机收发](../tickets/e91-mobile-projects/E91-mobile-projects-integration-report.md) 六项操作核验通过。[终端历史](../tickets/e92-project-runs/E92-project-runs-integration-report.md) 128 通过。[手机恢复](../tickets/e93-mobile-run-recovery/E93-mobile-run-recovery-integration-report.md) 四项操作和接口 71 项通过。命令和预期边界见各分报告。测试按计划的文件集合并执行，临时目录和缓存参数按当前环境调整。初次 mypy 日志路径拼接错误导致命令未启动，改用固定日志名后通过。

## 系统集成结论

`python -m pytest -q -p no:cacheprovider tests/network/test_multi_project_live.py tests/network/test_g7_run_routing.py --tb=short` 四项通过。E90 → E91 两项目并发完成，B 先完成后 A 迟到回复仍归 A。全局满额时并发受限。E90 → E93 断线后补齐间隙并跟随原运行。E92 与 E93 各自验证持久化历史和只读详情，沿用原运行 ID。未做手机端到端实机联调。按 G7 交付范围通过。

| 默认事项 | 采纳值 | 更改影响 | 可选动作 |
|---|---|---|---|
| A1 协议关联 | 每条连接仅等待一个命令回执 | 扩展双端帧需复审 ADR-003 | accept / amend / reject |
| A2 范围 | 路线图十项及新增五项 P0 | 另含待办需重核需求与验收 | accept / amend / reject |

# 2026-12-23 · E94 整改后复验

## 评审发现

构建前 `python .heagent/skills/bmad-agent-po/scripts/tickets.py status docs/g7-multi-project` 9 done、94.1 built，无 blocked、unknown 或依赖冲突。五份回顾各镜头未闭合 0，评审均有去向。brief 无新增延期项，无未决 Critical。首轮问题和复测见 [E94 报告](../tickets/e94-terminal-recovery/E94-terminal-recovery-integration-report.md)。

## 质量门禁

在 15f7c590 独立 Git 工作树运行，`export PYTHONPATH="$PWD/src:$PWD" PYTHONDONTWRITEBYTECODE=1`，`out` 为宿主 `.heagent/tmp/g7-multi-project/94.1` 绝对路径。

| 命令 | 观察 |
|---|---|
| `python -m pytest -q -p no:cacheprovider --tb=short` | 7043 通过、73 跳过、31 未选、1 预期失败、1 条 Starlette 弃用警告 |
| `python -m ruff check --no-cache src tests scripts examples` | 通过 |
| `python -m ruff format --check --no-cache src tests scripts examples` | 639 文件通过 |
| `python -m mypy --cache-dir=$out/mypy src` | 257 文件通过 |
| `python -m bandit -q -r src -ll` | 退出 0 |
| `python -m mkdocs build --strict --site-dir $out/site` | 通过 |

## 系统集成结论

`python -m pytest -q -p no:cacheprovider tests/network/test_multi_project_live.py tests/network/test_g7_run_routing.py tests/network/test_terminal_recovery.py tests/cli/test_runs_cmd.py tests/network/test_ws_project_admission.py tests/test_g7_rules_snapshot.py tests/test_shipped_assets.py --tb=short` 共 128 通过，已包含在全量内。E90 隔离与规则、E91 提交拒绝与迟到归属、E92 只读历史、E93 重连、E94 淘汰后按原 ID 恢复均通过。手机端按清单核对，未做 Android、Windows、真实沙箱实机验收。

| 账本 | 默认裁决 | 替代影响 | 可选动作 |
|---|---|---|---|
| A1 | 每条连接一次等待一个命令回执 | 如扩展协议，需复审 ADR-003 | accept / amend / reject |
| A2 | 路线图十项及新增五项 P0 | 扩大范围需复核需求与验收 | accept / amend / reject |

## 2026-12-24 追加范围验收（阻塞）

### 评审发现

快照 `5e61c430`，15 票中 12 条 done、3 条 built，无 blocked 票或 unknown。五份评审与回顾齐备。E94 三审联合回归 185 通过，见 Step 07。94.5 覆盖 R15、R17、R18 的旧取消记录维护，94.2、94.4、94.6 覆盖 R19 / AC12，94.3、94.4 覆盖 R20 / AC13。

### 质量门禁

`python -m ruff check --no-cache src tests scripts examples` 通过。`python -m ruff format --check --no-cache src tests scripts examples` 失败，640 文件符合，1 文件需格式化。Ruff 0.16.10 与 requirements.lock 相同。`python -m ruff format --diff --no-cache src/heagent/cli/slash.py` 确认 94.2 的 `complete_slash_names` 前多一空行，两处切片缺空格。无写入。

### 系统集成结论

本轮未放行。先处理 94.2 格式问题，再重跑质量门禁、全量与跨项目集成。旧放行结论不覆盖本次追加范围。

## 2026-12-24 追加复验 2647f07d（未放行）

### 评审发现

15 票中 12 条 done、3 条 built，未见 blocked 票或 unknown，五个 epic 均有回顾和未闭合 0 的结论。94.2 的格式问题已解除。独立验证树与交付树使用同一提交，测试输出保存在两树旁的 evidence08 目录。

### 质量门禁

| 命令 | 结果 |
| --- | --- |
| `python -m ruff check --no-cache src tests scripts examples` 与 `python -m ruff format --check --no-cache src tests scripts examples` | 通过，641 个文件格式符合 |
| `python -m mkdocs build --strict --site-dir "$out/site"` | 通过 |
| `python -m mypy --cache-dir="$out/mypy" src` | 258 个源文件通过 |
| `python -m bandit -q -r src -ll` | 退出 0，有抑制注释警告 |
| `python -m pytest -q -p no:cacheprovider --tb=short` | 7077 通过，3 失败，73 跳过，31 未选，1 预期失败，1 警告 |
| `python scripts/quality_gate.py --check-runtime-state-clean` | 运行态目录 0 文件 |

`python -m pytest -q --tb=short tests/network/test_multi_project_live.py tests/network/test_g7_run_routing.py tests/network/test_terminal_recovery.py tests/cli/test_runs_cmd.py tests/network/test_ws_project_admission.py tests/test_g7_rules_snapshot.py tests/test_shipped_assets.py tests/test_chat_input.py tests/test_cli_run_prompt.py tests/test_slash.py tests/network/test_cli_event_hub.py tests/network/test_cli_ws_e2e.py tests/test_run_store_stale_running.py tests/network/test_run_detail_endpoint.py` 共 284 通过。覆盖 E90–E94 项目隔离、满额拒绝和迟到归属、断线恢复、历史回看、旧取消与超时、输入建议、多轮图片、目录异常。手机按清单核对，未做真机和图形剪贴板验收。

### 系统集成结论

全量未通过。tests/test_git_tools.py:240、249 的夹具配置 HeAgent Test，但提交身份环境变量覆盖为 Codex。已从验证环境移除身份变量，未复跑。tests/test_security_suppressions.py:76 报 src/heagent/cli/chat_input.py:49 的 S603 缺少同一行 B603 对应注释。恢复时核对固定命令调用与抑制依据，按 94.2 写集修正，复跑失败项及全量。保留原始断言。

## 2026-12-24 最终复验 5d327bb3

### 评审发现

E90–E94 五份评审未闭合均为 0，回顾及逐 epic 报告齐备。验收前 12 条 done、3 条 built，无阻塞票或未决问题。首次失败保留在上文。测试不继承 Git 作者及提交者变量后，两项归属测试通过。94.2 在固定参数调用处补齐 B603 和中文理由，未改变命令与执行方式。两项 Git 用例及 `tests/test_security_suppressions.py` 共 5 项通过。

### 质量门禁

使用独立工作树 `5d327bb33eebf2d741218a7c8f03fe4134dd89ad`，`PYTHONPATH` 依次指向该树的 src 和根目录。复跑上节表内全部命令和同一条跨项目命令，输出位于独立树旁 `final-evidence`。

| 检查 | 实测 |
| --- | --- |
| Ruff 检查及格式 | 通过，641 文件 |
| MkDocs 严格构建、mypy | 通过，258 个源文件类型检查无误 |
| Bandit、运行态清洁检查 | 均退出 0，有既有抑制注释警告，运行态文件 0 |
| 跨项目与终端回归 | 284 通过 |
| 全量基线 | 7080 通过，0 失败，73 跳过，31 未选，1 预期失败，1 条 Starlette 弃用警告 |

### 系统集成结论

| 需求 | 范围 | 证据与结果 |
| --- | --- | --- |
| R01–R13 | E90、E91 | 项目隔离、规则快照、容量拒绝与迟到回复归属通过。客户端清单核对 AC01、02、03、05。 |
| R14–R18 | E92、E93、E94-S01/S05 | 最近运行、跨项目拒绝、断线恢复、取消与超时回查通过。清单核对 AC08–11。 |
| R19 / AC12 | E94-S02/S04/S06 | 补全、编辑、单次提交、剪贴板异常保稿、连续两轮 WS 图片逐字节还原通过。 |
| R20 / AC13 | E94-S03/S04 | 本地建议采纳编辑、跨轮清除、异常回收及调用次数通过。 |

本次覆盖代码与清单交付范围。未实测手机、Windows 终端、图形剪贴板和真实沙箱。跳过与未选测试不计入通过数。

| 账本 | 默认裁决 | 可选动作 | 本次处理 |
| --- | --- | --- | --- |
| A1 | 每条连接一次只等待一个命令回执 | accept / amend / reject | accept |
| A2 | 路线图十项及新增五项 P0 | accept / amend / reject | accept |

2026-12-24 `auto` 模式自动放行（Step 08，5d327bb3，G7 含 E94 追加范围，用户答复原文「auto」，账本 2 条按默认值放行）。
