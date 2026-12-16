# E88 系统集成验收

实现版本 `9d4714f1`，2026-12-16。专项合并在 `07b9e1a6` 执行，后续同步快照并补充枚举说明，最终在完整克隆回归。

## 评审发现

三审范围内未闭合 0，未决 Critical 0。集成复核发现 CronJobState 缺少公开说明，已回到 S07 修正并通过文档测试。租约代次只保护台账写入，不能保证外部副作用恰好一次。

| 需求 | 测试文件（tests/ 下） | 观察 |
|---|---|---|
| R13 | test_ledger_claim.py、test_file_locking.py | 双实例与多进程竞争唯一持有，旧代次写回被拒绝，取消后安全释放 |
| R14 | test_cron_once.py | 跨分钟去重，失败重试，完成后恢复清理 |
| R15 | test_image_start.py | 离线入口验证通过，干净镜像待 A92 |
| R16 | test_compose_storage.py | 双卷声明和本地重开通过，容器重建待 A92 |
| R17、R21 | test_cron_validation.py | 创建和运行使用一致语法，空片段被拒绝 |
| R18 | test_cron_overlap.py | 重叠成功、失败、中断及长任务续租均可观测 |
| R19 | test_benchmark_history.py | 离线基线超 10% 被阻断，下载失败与首次运行分开，真实 Actions 待 A92 |
| R20 | test_release_intent.py、test_release_workflow_contract.py | 仅测试运行不发布，未实际发布 |
| R22 | test_image_version.py | 多键覆盖反例被拒绝，实际 OCI 标签待 A92 |

## 质量门禁

- `python -m pytest -q tests/test_benchmark_history.py tests/test_compose_storage.py tests/test_coverage_ledger.py tests/test_cron_once.py tests/test_cron_overlap.py tests/test_cron_validation.py tests/test_file_locking.py tests/test_image_start.py tests/test_image_version.py tests/test_ledger_claim.py tests/test_release_intent.py tests/test_release_workflow_contract.py tests/test_window_reset.py` 通过 252 项，跳过 1 项（HEAD 无版本标签）。
- `PYTHONPATH="$PWD/src" python -m pytest -q tests/test_run_commits.py tests/test_verify_world.py tests/test_output_contract.py tests/test_ledger_claim.py tests/test_cron_once.py tests/test_cron_overlap.py` 通过 125 项，覆盖 E85、E86 的运行事实、输出契约与 E88 的竞争、重试和恢复。
- `python .heagent/tmp/Goal-6/step08/e2e_p2_ledger.py` 本地探针 4/4 通过。快照写入、干净返回 0、残留返回 1 且指出路径、未声明返回 2。探针为本机临时文件。
- 完整 Git bundle 克隆中 `PYTHONPATH="$PWD/src" python -m pytest -m 'not integration and not benchmark' -q --tb=short` 6686 passed、70 skipped、31 deselected、1 xfailed、1 warning。首次工作区回归暴露枚举说明、相对路径及未跟踪技能头部问题。嵌套工作树的暂停恢复测试两次在 Git 状态采集时超出 2 秒，单测及独立完整克隆均通过。测试进程未覆盖 Git 作者，未修改超时或本机技能。
- `ruff check src tests`、`ruff format --check src tests`、`mypy src`（251 文件）、`python scripts/contract_snapshot.py --check`、`python scripts/static_contract_check.py` 均通过。`mkdocs build --strict -d /tmp/e88site` 通过。额外尝试 wheel 构建时缺少 hatchling，未生成 wheel。
- `python -m pytest -m integration tests/test_sandbox_docker_integration.py -q -rs` 因无 Docker 守护进程跳过 8 项。

## 系统集成结论

本地范围通过。A92 的四项实机结果仍待取得，未计通过。未推送、未发布。
