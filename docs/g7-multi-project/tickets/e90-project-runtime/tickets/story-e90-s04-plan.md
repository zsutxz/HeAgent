---
title: "E90-S04 · 核对项目与全局容量拒绝"
ticket: 4
status: built
baseline_revision: d233f24c1c06cbdcba8029628c5c7c863e6cc535
---

# E90-S04 · 核对项目与全局容量拒绝

仅 90.4，依据 `brief.md`、`architecture-multi-project/architecture-multi-project.md` 的 G7-ADR-003、005、`e90-project-runtime.md`、`entries.toml` 第 4 项及 90.1 的实现说明。覆盖 R11–R13。风险 high，after = [90.1] 已 built，hitl = false，parallel_group = runtime，与下条不同，串行执行。

## Tasks & Acceptance

<frozen-after-approval>

1. 核对 `HttpRunService` 的容量检查顺序、记录创建与名额释放，以及 `SubmissionCache` 的成功重放和失败清槽。保留已有容量配置和错误码。
2. 使用阻塞执行器，项目上限 1、全局上限 2。各次新请求用不同 `request_id`，逐次检查错误码、记录数与在途数。
3. 释放名额后核对历史记录和执行次数，再以新键手动重发同一请求。

- AC1（R11、R12）A 占一席时，A 新请求返回 `run_conflict`，新增零条。B 获得不同的运行 ID，可按 ID 找到 B 的记录。
- AC2（R12、R13）A、B 占满全局时，空闲项目 C 返回 `total_inflight_limit`，同时满额的 A 优先返回 `run_conflict`。两次拒绝各新增零条，在途数不变。
- AC3（R12）释放后无自动执行，记录仍为两条。仅在手动重发 A 后新增一条，运行 ID 独立且归属 A。

</frozen-after-approval>

## Verification

宿主在仓库根目录执行，实施方不跑门禁、不 mark、不改进度、不提交。

```sh
python -m pytest -q tests/network/test_http_run_service.py
```

反证时分别交换容量检查顺序、让拒绝路径提前存入记录、在名额归还时自动补发。对应断言应分别在错误码、拒绝后记录数、手动重发前记录或执行次数上失败。

## Implementation Notes

### Code Map

- `src/heagent/network/http_server/service.py` 的 `start_run` 处理请求键，`_start_run_now` 在 `_store` 前检查项目和全局容量，`_execute` 归还名额。
- `src/heagent/network/ws_submission_cache.py` 的 `SubmissionCache.reserve` 和 `drop` 管理提交窗口。
- `tests/network/test_http_run_service.py` 的 `TestTotalInflightLimit` 和 `_drain` 支持容量场景与收尾。

### Design Notes

沿用 90.1 按 ID 核对服务记录的方式。服务现有判断已符合 ADR-005，优先补回归覆盖。服务直接调用使用独立请求键，项目 WS 适配器仍自行按项目和键处理幂等。手机草稿、提示与交互由客户端清单负责。

### Plan Change Log

- 初始 draft。环境未提供 `skill_read_resource`，本地未找到 loop 的 `references/workflow-step-06.md`。bmad-build 启动返回 `uv: not found`，按宿主明确提供的 90.4 契约手工执行。

### 实现与评审结论

仅新增容量回归测试。宿主复跑计划命令 82 通过，全量 6916 通过。独立 R1 通过，R2 优先级反证命中错误码，首审指出另两项证据缺失。已在 `.heagent/tmp/g7-multi-project/90.4/` 用 `extra.py` 进程内提前存档和模拟释放时自动重发，分别捕获记录数 2 对 1、3 对 2，退出变异进程后复跑 82 通过。无遗留发现。
