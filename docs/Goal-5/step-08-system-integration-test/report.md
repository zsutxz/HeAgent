---
type: step-report
step: 08
goal: Goal-5
tested_at: 2026-11-29
head: ef1b97cf
verdict: 通过（放行）
---

# Step 08 · 系统集成及测试（Goal-5 / E80 主循环崩溃后自动续跑）

## 一、范围与环境

- **被测对象**：E80 全部 10 条 entry（80.1–80.10）+ 收口轮 13 处落改；`git diff 17f4ac5a..HEAD`。
- **环境**：仓库根 `/workspace`；解释器 `.heagent/tmp/py311-venv-linux/bin/python`（3.11，含 pytest/ruff/mypy/bandit）；
  node `v20.18.1` 已进 PATH（前端用例不 skip）；无外网、无 DNS、本容器非 daemon 宿主。
- **与本 goal 相关的入口**：`scripts/contract_snapshot.py --check`（契约面）、`pytest` 全量（`-m "not integration and not benchmark"`）、
  `ruff check` / `ruff format --check`（`src tests scripts examples`）、`mypy src`、`bandit -r src/ -ll`、`mkdocs build --strict`。

## 二、集成场景与确切结果

| # | 场景 | 命令 | 结果 |
|---|---|---|---|
| I1 | story 间协作主路径（s01 清单 → s03 扫描器 → s04 可见性 → s10 清单日志） | `pytest tests/test_auto_resume_{judge,scan,visibility,contract}.py tests/test_run_store_stale_running.py -q` | **88 passed in 3.71s** |
| I2 | 配置面三档 + `enabled=False` 归一化（真 `Settings`） | `PYTHONPATH=src … effective_mode(Settings(...))` | off / report / resume / off（归一化）四态与规格一致 |
| I3 | 真机 `report` 档承兑证据 | `grep -ahE ' WARNING \[heagent\.agent\.auto_resume\] run_auto_resume ' logs/*.log` + 读快照 | **1 行**；快照 `status=failed`、`updated_at` 保留、`metadata.auto_resume` 已摘 |
| I4 | 契约零漂移 | `contract_snapshot --check`；`pytest tests/test_events_jsonl.py tests/network/test_ws_event_contract.py -q` | 五份 `[OK]`；**42 passed** |
| I5 | 文档 / 台账 / 安全口径 / 发版契约 | `pytest tests/test_docs_links.py tests/test_frame_index_contract.py tests/test_deferred_id_registry.py tests/test_deferred_ledger.py tests/test_security_posture_contract.py tests/test_workflow_transition_reason.py tests/test_release_workflow_contract.py -q` | **107 passed / 1 skipped in 7.54s** |
| I6 | 失败与恢复路径（off 档真 run + `resume()` 进 run 前失败） | `pytest tests/test_auto_resume_scan.py -q -k "off_mode_real_run or failure_before_the_run_loop"` | **2 passed** |
| I7 | 架构契约 + 收口后格式 | `pytest tests/test_architecture_contracts.py -q`；`ruff format --check src tests scripts examples` | **42 passed**；563 files already formatted |

## 评审发现

- **Critical 0 / High 0 / Medium 0 / Low 2**（本步新发现）：
  - **L1（已修）** `tests/test_architecture_contracts.py` 在 HEAD 上 `ruff format --check` 不过（3 处折叠/换行）⇒
    仓库自带的静态门会红。核实为**既有漂移**：该文件最近改动 `af9ff980`（2026-11-28，审计批），**不在** `17f4ac5a..HEAD`
    区间内 ⇒ 非 E80 引起。按 Step 08「只修本步发现的集成缺陷」做 **format-only** 修复（不改任何断言），修复后
    `ruff check` / `format --check` 全绿、该文件 **42 passed**。
  - **L2（记录不改）** `resume` 档真机承兑缺失：真机只验证了 `report` 档；`trigger="auto"` / 失败前缀只有单测证据
    （`StubProvider`）。原因 = 本容器既非 daemon 宿主、也无第二条 run 入口（与 80.7 同因）。去向 = epic 的
    `-integration-report.md` 「发现」段 + `-review.md`「证据等级」条；上线前置条件由 A79（跨进程 claim / workspace 互斥）、
    A82（取消/退出面）、A83（`resume` 档可见性）承接。
- 三审报告《`epic-80-crash-auto-resume-review.md`》的发现闭环已核：每条带层内去向，**未闭合 0**（C0 / H2 已落改 /
  M16 / L25）。epic `-retrospective.md` 的 `## 三审记录` 四行计数一致。
- `brief.md` **无「延期项」段** ⇒ 出 goal 三类条目 0 条，放行条件「只剩三类」满足（空集也须核对，故列出）。

## 质量门禁

| 门 | 命令 | 结果 |
|---|---|---|
| 契约快照 | `scripts/contract_snapshot.py --check` | 五份 `[OK]`（public / routes / exceptions / transport_errors / error_codes） |
| 全量回归 | `pytest -m "not integration and not benchmark" -q`（node 已进 PATH） | **6093 passed / 2 failed / 18 skipped / 30 deselected / 1 xfailed in 351.25s** |
| 失败归因 | `scripts/verify_baseline.py tests/test_epic35.py::TestWebFetchGuardContent -q` | **VERDICT: environmental**（工作树 2 failed / HEAD 副本同样 2 failed；根因 = 容器无 DNS，`web.py:78` 的 `getaddrinfo("example.com")` 报 `[Errno -3]`） |
| 静态检查 · ruff | `ruff check src tests scripts examples` | `All checks passed!` |
| 静态检查 · format | `ruff format --check src tests scripts examples` | **563 files already formatted**（修复 L1 后） |
| 静态检查 · mypy | `MYPYPATH=src mypy src` | 仅 1 条既有平台噪声 `src/heagent/tools/sandbox/winjob.py:91 WinDLL [attr-defined]`（与本次改动无关） |
| 静态检查 · bandit | `bandit -r src/ -ll` | 0 High / 0 Medium（2 Low，已知 `nosec` 家族噪声） |
| 文档构建 | `mkdocs build --strict` | exit 0，`^(WARNING\|ERROR)` **0 行** |

> 全量门禁里 2 条红是本仓**已知环境产物**（容器无 DNS），按 `docs/testing.md` 的分诊口径用 `verify_baseline` 判为
> environmental，与 E80 改动无关；除这两条外全绿。

## 系统集成结论

- **放行**。E80 的 10 条 entry 全部交付并逐条过 entry 级收口审查，epic 三审「未闭合 0」，集成场景 I1–I7 全部通过，
  质量门禁除 2 条环境产物外全绿，无未决 Critical。
- **能力边界（如实记录）**：默认关与 `report` 档是**真机实证**形态；`resume` 档是**单测覆盖 + 并发面风险已登记**的形态
  （A79 / A82 / A83 / A84），不建议在任何部署配置里开 `RUN_AUTO_RESUME_MODE=resume` 直到四项收敛。
- **收口动作**：按 Step 08「放行顺序固定」逐条 `mark done`（10 条）+ goal 状态置 `done` + 决策日志记一行；本步不新增
  entry、不改 `tickets.toml` 与已冻结的 epic Requirements。

---

**第二轮 · E81（2026-11-29，自动续跑残余风险闭合）** —— 以下三节与第一轮同层级，标题自带轮次后缀。

## 评审发现（第二轮 · E81）

- E81 的六条 Requirement 全部真交付（R1 跨进程唯一执行者 / R2 workspace 串行 / R3 续跑不拥有会话文件 /
  R4 取消与退出 drain / R5 可见性 + 只读重算 / R6 sweep 先于 prune），`off` / `report` 两档零行为变化未破。
- E81 收口三审（`tickets/epic-81-auto-resume-hardening/epic-81-auto-resume-hardening-review.md`）合并计数
  Critical **0** / High **2** / Medium **7** / Low **15**，**全部带层内去向、未闭合 0**；两条 High 已当轮落改：
  ① 额度按占位计数导致候选永久丢失（改 `_RESUMED_RUN_IDS`）；② 只读自证指纹恒真（`glob` → `rglob`）。
- 未决 Critical：**0**；`tickets.py status` 无 `blocked` / `unknown` / `problems`。
- 延期项复核：`docs/Goal-5/brief.md`「延期项」仅 1 条，类别 = **外部前置**（真机双入口承兑需宿主写 `.env` + 重启
  daemon + 两入口人工时序）⇒ 属出 goal 三类之一，不阻塞放行。

## 质量门禁（第二轮 · E81）

| 门 | 命令 | 结果 |
|----|------|------|
| 全量回归（node 在 PATH） | `pytest -m "not integration and not benchmark" -q` | **6146 passed / 2 failed / 18 skipped / 30 deselected / 1 xfailed**（502s） |
| 两条红的分类 | `scripts/verify_baseline.py "tests/test_epic35.py::TestWebFetchGuardContent" -q` | `VERDICT: environmental`（工作树与 HEAD 副本同谱 2 failed，根因 = 容器无 DNS） |
| 静态检查 | `ruff check src tests scripts` / `ruff format --check src tests scripts` | `All checks passed!` / `559 files already formatted` |
| 类型检查 | `mypy src` | 仅既有 `tools/sandbox/winjob.py:91 WinDLL` 平台噪声（244 文件） |
| 安全扫描 | `bandit -r src/ -ll` | 0 High / 0 Medium（仅 4 处已知 `nosec` 提示） |
| 契约基线 | `scripts/contract_snapshot.py --check` | 五份 `[OK]` |
| 文档站 | `mkdocs build --strict` | exit 0 / 0 WARNING |

## 系统集成结论（第二轮 · E81）

逐 epic 集成场景（E81 内部跨 story）与跨 epic 端到端（E80 × E81）全部通过，确切命令与结果见
`tickets/epic-81-auto-resume-hardening/epic-81-auto-resume-hardening-integration-report.md` 的 I1–I7。
真机侧补一条只读证据：`heagent runs auto-resume --runs-dir .heagent/runs --limit 3` 在 **7030** 份真实快照上
正常产出（`resumable=0 skipped=3 scanned=3/7030`，含本会话自己那条 `running` + `in_flight_tool:` 拒绝面），
退出码 0、零写盘。

**结论：E81 可放行**（逐条 `mark done` + epic 容器置 `done` + goal 保持 `done`）。

**后续加固（2026-12-01）**：单次入口的收尾链已由 `run_lifecycle.settle_after_close()` 统一
（`close(drain_auto_resume=False)` → `announce` → `settle_auto_resume_tasks()` → 打断兜底），四个 `fix(e81)` 提交
（`b5f0066a` / `b214d2ab` / `fc6ac862` / `0b084d63`）的逐条记账见 `docs/Goal-5/progress.md` 的
**2026-12-01 记录 · 83.1**（同日另有 8 条 2026-12-01 记录，按 `83.1` 认这一条）。
本节只记指针，E80 / E81 两轮的集成结论与计数逐字未动。
