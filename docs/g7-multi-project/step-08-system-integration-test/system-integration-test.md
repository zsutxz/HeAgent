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
