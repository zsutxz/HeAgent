# ADR-001 · CI 基准回归强制门禁

> **状态**：accepted（Epic 63 retro 提案，2026-11-18 用户批准）
> **来源**：plan `tickets/epic-63-测试体系增强/tickets/story-63.5-perf-baseline-plan.md`；commit `cab4552`
> **治理面**：`.github/workflows/ci.yml` benchmark job

## 背景

Epic 63 引入均值回归门禁。E88-S06 复核发现，`actions/download-artifact` 默认只查当前运行。原步骤未指定历史 `run-id`，还忽略了下载错误，导致已有历史时仍可能跳过比较。把历史和本次结果放在同一目录上传也会让工件逐次累积。

## 决策

`benchmark` 作业仅授予 `contents: read` 和 `actions: read`。使用 `gh api` 在本仓库 `ci.yml` 下按默认分支、`push` 事件和成功结论查询最近一条运行。`scripts/benchmark_history.py select` 复核来源仓库、分支、事件、结论和运行 ID，排除当前运行。下载前就在日志和步骤摘要中记录仓库、分支、运行链接、提交 SHA 和工件名。

| 查询或下载结果 | 门禁行为 |
| --- | --- |
| 查询成功且总数为零、列表为空 | 显式输出 `first=true`，验证本次结果后建立首份基线 |
| 查到受信运行 | 将令牌和 `run-id` 传给 `actions/download-artifact@v4`，只下载该次的 `benchmark-data` |
| 查询失败、响应异常或来源不符 | 作业失败 |
| 所选工件缺失、过期或下载失败 | 作业失败，不回退到首次流程或更旧运行 |

继续在 `ubuntu-latest` 和 Python 3.11 上运行 `pytest -m benchmark`，覆盖使用 fixture 的基准和独立比值断言。`--benchmark-json` 只写本次 `current.json`。历史解压到独立目录，允许旧版机器子目录，但必须恰好有一个 JSON。仅当门禁通过时上传本次文件，保留 7 天。

`check` 要求两份 `machine_info` 的系统、架构、Python 实现和完整版本一致，允许临时主机名不同。以 `fullname` 配对，逐项比较 `stats.mean`。任一当前均值大于历史均值的 1.10 倍即返回非零，恰好增加 10% 通过。摘要列出配对数、前后均值和变化率。新增用例随本轮归档，历史用例缺失即失败。无共同用例、重复项、空数据、非正或非有限均值以及环境不匹配均使作业失败。

## 验证与限制

本地运行 `python -m pytest -q tests/test_benchmark_history.py`，用离线响应和基准样本覆盖来源、首次流程、失败分支及阈值边界。共享 runner 的硬件和负载仍可能波动。Python 补丁版本变化或超过保留期后，需先处理基线兼容性或可用性问题，门禁不会自动重置。

外部验收单列。需在 GitHub Actions 上核对只读令牌的跨运行下载、摘要中的来源与实际工件、连续运行的单文件归档，以及真实下载失败和已知超阈值回归时的作业结论。

## 显式重建基线

工件过期、Python 补丁升级或有意删除基准用例导致旧基线无法使用时，先复核失败日志。由维护者将仓库变量 `RESET_BENCHMARK_RUN` 设为该来源运行的数字 ID。仅匹配此来源时记录重置并验证本次数据，默认分支下一次成功 push 后新来源 ID 自动恢复比较，随后清除变量。查询异常、来源不符均不能通过此途径跳过。
