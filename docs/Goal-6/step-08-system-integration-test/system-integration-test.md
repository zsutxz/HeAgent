# G6 系统集成报告

## 评审发现

2026-12-21 核验 `fe02fefb`。六个 epic 的回顾齐备，范围内未闭合 0，无未决 Critical。E89 的 13 项发现由 89.9–89.12 承接。按[延期项](../brief.md)保留 A89（目录改名保护待用户裁决）、A92（真实镜像启动、双卷重建、OCI 标签和 Actions 性能基线缺证）。A91 已闭合。未实跑 Windows。旧快照缺少区间信息时存在示例与生成结构重合的兼容边界。

## 质量门禁

构建前 `python .heagent/skills/bmad-agent-po/scripts/tickets.py status docs/Goal-6` 共 43 条，30 done、1 dropped、12 review，无 blocked 或 unknown。同目录 `next` 无待开工或阻塞条目。E84–88 沿用已放行报告，各组命令与观察见链接。E89 本轮逐项复验。

| 集成记录 | 场景与结果 |
|---|---|
| [E84](../tickets/epic-84-container-git-metadata/epic-84-container-git-metadata-integration-report.md) | 容器元数据保护与执行入口，114 通过 |
| [E85](../tickets/epic-85-run-facts-and-verify-world/epic-85-run-facts-and-verify-world-integration-report.md) | 运行事实与验证，28 通过 |
| [E86](../tickets/epic-86-self-report-switches/epic-86-self-report-switches-integration-report.md) | 输出契约与完成信号，102 通过 |
| [E87](../tickets/epic-87-p5-tradeoff-doc/epic-87-p5-tradeoff-doc-integration-report.md) | 容器生命周期取舍，8 通过 |
| [E88](../tickets/epic-88-audit-remediation/epic-88-audit-remediation-integration-report.md) | 审计整改，252 通过、1 跳过，跨模块 125 通过 |
| [E89](../tickets/epic-89-context-rules/epic-89-context-rules-integration-report.md) | 规则发现、诊断、请求隔离与恢复，21 组验证通过 |

### 跨模块验证

在 `fe02fefb` 隔离检出根目录执行 `export PYTHONPATH="$PWD/src"`。

| 命令 | 结果 |
|---|---|
| `python -m pytest -q tests/test_context_rules_lifecycle.py tests/test_verify_world.py tests/test_auto_resume_end_to_end.py tests/test_run_commits.py tests/test_completion_signal.py` | 58 passed in 60.67s (0:01:00) |

覆盖运行事实、完成信号、规则快照、重试、取消与自动恢复。另用同一份 E86 运行快照验证 E85 ledger。从隔离检出执行 `python -m pytest -q --basetemp="$D/evidence" tests/test_output_contract.py::test_output_contract_retries_once_then_persists`，1 通过。`D` 如下。以下命令从主工作区执行，复用原快照。

```bash
set -eu
D="$PWD/.heagent/tmp/g6verify"
repo="$D/check"
export PYTHONPATH="$repo/src" HEAGENT_HOME="$D/home"
mkdir -p "$HEAGENT_HOME"
id=8ce79063b55c4d129c291ee64076da92
snapshot=$(find "$D/evidence" -type f -name "$id.json")
test -f "$snapshot"
runs=$(dirname "$snapshot")
cd "$(dirname "$runs")"
check_ledger() {
  rc=0
  python "$repo/scripts/verify_world.py" ledger --run "$id" --runs-dir "$runs" --root "$PWD" || rc=$?
  test "$rc" -eq "$1"
}
check_ledger 0
mkdir -p .heagent/tmp
mkdir .heagent/tmp/a
check_ledger 1
rmdir .heagent/tmp/a
check_ledger 0
id=missing-snapshot
check_ledger 2
```

重问后快照声明 `.heagent/tmp/a`，无残留返回 CLEAN 0，创建空目录后准确点名该路径并返回 LEAK 1，移除后恢复 CLEAN 0。缺失快照返回 UNVERIFIABLE 2。四次均符合预期。

### 完整门禁与先前阻塞

`c8be69b9` 上 `python scripts/quality_gate.py` 退出 1，运行态变化文件为 `.heagent/runs/63f8f90b01e843c180e8245850c2e74e.alive`。`logs/heagent-20261220-092659.log` 显示同 ID 会话 09:33:39–09:46:19 正在执行门禁，符合工具在途心跳机制，未独立追踪写入进程。首次隔离验证遗漏 `HEAGENT_HOME`，ledger 返回 2，补设后通过。

在隔离检出 `fe02fefb` 运行 `python scripts/quality_gate.py` 退出 0。静态契约、契约快照、冒烟 2 项、默认回归 6862 通过、73 跳过、31 未选、1 预期失败，覆盖率 93.34%（要求 87%）。Starlette 使用旧 AnyIO 别名产生 1 条弃用警告。Ruff、格式、mypy 257 文件、Bandit 阈值及运行态检查通过。`python scripts/quality_gate.py --check-runtime-state-clean` 退出 0，运行目录 0 文件。隔离检出未安装 pre-commit 钩子，门禁直接执行。

## 系统集成结论

验收通过，可按 G6 授权放行 89.1–89.12。保留 84.7 的 dropped 状态。默认裁决见[进度账本](../progress.md)。
