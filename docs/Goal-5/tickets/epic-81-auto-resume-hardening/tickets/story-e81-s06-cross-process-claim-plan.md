---
ticket: 6
ref: 81.6
code: E81-S06
epic: epic-81-auto-resume-hardening
risk: high
hitl: false
covers: ["R1"]
baseline_revision: 351f4983d11ca97739cb1a689422f872a7d54e0e
status: built
---

# E81-S06 · 跨进程续跑唯一执行者（A79 上半）

## Tasks & Acceptance

映射到 epic 的 **R1**（← A79 上半）：「同一 run 在任意进程下最多一个执行者；被挡下的一方留下可检索的
`reason`（不是静默跳过）」。现状 `AUTO_RESUME_MAX_PER_PROCESS` 与 `_ATTEMPTED_RUN_IDS` 只在**进程内**
生效 ⇒ CLI + GUI/daemon 同时启动时，各自扫到同一个可续 run 会续两遍。

- [x] **T1** 新增 `_claim_lock_path(run_id)`：**按 run** 一文件的跨进程锁
      （`<AUTO_RESUME_LOCK_DIR>/auto_resume-<run_id>.lock`）；`AUTO_RESUME_LOCK_DIR = Path(".heagent")`
      为 cwd 锚定的锁根（与 `goal/mutex.py` 同口径），`AUTO_RESUME_LOCK_TIMEOUT = 5.0`。
- [x] **T2** `_resume_all` 的临界区由「标记 + 公告 + `resume()`」扩成「**抢锁 → 二次确认 → 标记 →
      公告 → `resume()`**」整段，锁用 `heagent.pub.persist.file_lock`（POSIX flock / Windows
      msvcrt.locking，获取/释放经 `asyncio.to_thread` 卸载，advisory 锁随进程退出自动释放）。
- [x] **T3** 新增 `_confirm_under_lock(run_id)`：锁内重读快照并按 **`judge_closed_auto_resume`**
      口径判定（不是第一次那个 `judge_auto_resume`——后者靠「不在 sweep 清单里」承载三信号，**不读**
      盘上的续跑痕迹，用它做二次确认会让「另一进程刚写完标记」漏判）。
- [x] **T4** 新增 `REASON_CROSS_PROCESS_CLAIMED = "cross_process_claimed"`：抢锁超时（`file_lock`
      到点抛 `OSError`）时记进 `report.skipped` + 一条逐 run WARNING，并进 81.2 的收尾汇总行。
      `OSError` 用「锁是否已拿到」分流：未拿到 ⇒ `cross_process_claimed`；已拿到 ⇒ 走既有
      `resume_failed` 回落（抽成 `_record_resume_failure`，两条路径共用一处善后）。
- [x] **T5** 取消分支加 `if not held: raise`：连锁都没拿到时盘上没有本进程写的标记，无善后可做，
      也就不该记 `cancelled_by_shutdown`（那条 reason 的语义是「标记已落盘、续跑被打断」）。
- [x] **T6** `docs/frame/agent.md` 的拒绝面枚举补 `cross_process_claimed`（跨产物守卫
      `test_documented_reject_reasons_match_the_code` 要求逐项相等 ⇒ 与常量同批落地）。
- [x] **T7** 新增 `tests/test_auto_resume_claim.py`（4 例）：被持锁挡下 / 锁内二次确认 / 锁按 run 分文件 /
      **两进程真并发**（`subprocess` × 2，共享 runs 目录与锁根）。

**不做**：不改 `judge_auto_resume` / 既有 6 条 `judge_*` 拒绝理由（`judge_closed_auto_resume` 亦逐字未动）；
`AUTO_RESUME_MAX_PER_PROCESS` 与 `_ATTEMPTED_RUN_IDS` 的进程内语义保留（文件锁不是它的替代品）；
不新增 `RunEventKind` / `RunStatus` 值 / `SCHEMA_VERSION` 变更；不引入新依赖；不改 `tests/test_architecture_contracts.py`。

**越界（宿主裁定 2026-11-29）**：`docs/frame/agent.md` 的一行枚举 —— 拒绝面枚举有跨产物守卫，新常量
不同批进枚举则守卫在提交点转红；用别的前缀躲开等于给该判据开口子（81.3 / 81.4 同先例）。`write_set` 已补。

## Code Map

| 落点 | 作用 |
| --- | --- |
| `src/heagent/agent/auto_resume.py::AUTO_RESUME_LOCK_DIR` / `AUTO_RESUME_LOCK_TIMEOUT` | 新增常数（+9，含 cwd 锚定与「不猜 runs 目录」的边界说明） |
| `src/heagent/agent/auto_resume.py::REASON_CROSS_PROCESS_CLAIMED` | 新增 reason 常量（+4） |
| `src/heagent/agent/auto_resume.py::_claim_lock_path` | 新增（+18）：按 run 分文件的锁路径 + 粒度理由 |
| `src/heagent/agent/auto_resume.py::AutoResumeScanner._confirm_under_lock` | 新增（+25）：锁内二次确认（`judge_closed_auto_resume` 口径） |
| `src/heagent/agent/auto_resume.py::AutoResumeScanner._record_resume_failure` | 新增（+18）：`resume_failed` 善后唯一落点 |
| `src/heagent/agent/auto_resume.py::AutoResumeScanner._resume_all` | 临界区重构（+43 / −17）：抢锁 → 二次确认 → 标记 → 公告 → resume；`OSError` 双分流；取消早退 |
| `src/heagent/agent/auto_resume.py::__all__` | `+2`：`AUTO_RESUME_LOCK_TIMEOUT` / `REASON_CROSS_PROCESS_CLAIMED` |
| `docs/frame/agent.md`（拒绝面枚举） | +1 行：`cross_process_claimed` |
| `tests/test_auto_resume_claim.py` | 新增 ~300 行 / 4 例（含 `subprocess` 两进程用例与驱动脚本） |

改动规模（`git diff --numstat`）：`src/heagent/agent/auto_resume.py` **+127 / −17**；
`docs/frame/agent.md` **+1 / −0**；`tests/test_auto_resume_claim.py` 新建（未跟踪，~300 行）。

新增用例：

- `test_a_held_lock_makes_the_second_process_skip`（判据 1：另一持有者持锁 ⇒ `cross_process_claimed`）
- `test_the_marker_written_by_another_process_wins_the_race`（判据 2：锁内二次确认 ⇒ `already_resumed`）
- `test_the_claim_lock_is_scoped_per_run`（粒度判据：不同 run 不同锁文件）
- `test_two_processes_resume_the_run_exactly_once`（判据 3：两个真进程 ⇒ 恰好一次执行）

新日志行样例（形态）：

```
run_auto_resume reason=cross_process_claimed run_id=<run_id> error=Failed to acquire file lock within 0.2s
```
（逐 run 行；同一批的收尾汇总行里对应 `skipped=[<run_id>:cross_process_claimed]`）

## Verification

### 1. 主判据（新文件 4 例，含两进程用例）

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_auto_resume_claim.py -q
....                                                                     [100%]
4 passed in 3.94s
```

### 2. 相邻回归面（自动续跑六文件 + 陈旧收尾 + agent loop + 架构契约 + 只读 CLI）

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_auto_resume_claim.py \
    tests/test_auto_resume_scan.py tests/test_auto_resume_visibility.py \
    tests/test_auto_resume_cancel.py tests/test_auto_resume_judge.py \
    tests/test_auto_resume_contract.py tests/test_auto_resume_drain.py \
    tests/test_run_store_stale_running.py tests/test_agent_loop.py \
    tests/test_architecture_contracts.py tests/cli/test_runs_cmd.py -q
206 passed in 19.71s
```

跨产物枚举守卫在列（`test_documented_reject_reasons_match_the_code`）⇒ 新 reason 与
`docs/frame/agent.md` 枚举逐项相等。

### 3. 注入反证（脚本 `.heagent/tmp/Goal-5/81.6/inject.py`，宿主亲自跑）

```
$ .heagent/tmp/py311-venv-linux/bin/python .heagent/tmp/Goal-5/81.6/inject.py
A: 去掉跨进程文件锁: RED (ok)  restored_identical=True
    FAILED tests/test_auto_resume_claim.py::test_a_held_lock_makes_the_second_process_skip
    FAILED tests/test_auto_resume_claim.py::test_the_marker_written_by_another_process_wins_the_race
    FAILED tests/test_auto_resume_claim.py::test_two_processes_resume_the_run_exactly_once
B: 锁内二次确认换成锁外那份陈旧判定: RED (ok)  restored_identical=True
    FAILED tests/test_auto_resume_claim.py::test_the_marker_written_by_another_process_wins_the_race
C: 锁改成整批一把（锁名不含 run_id）: RED (ok)  restored_identical=True
    FAILED tests/test_auto_resume_claim.py::test_the_claim_lock_is_scoped_per_run
VERDICT: all injections caught
```

三次复原 `sha256` 逐字节一致。**B 是本条 entry 最有价值的一次反证**：首版二次确认用的是
`judge_auto_resume`，`test_the_marker_written_by_another_process_wins_the_race` 当场转红
（`executed` 非空 = 同一个 run 被续了两遍）⇒ 换成 `judge_closed_auto_resume` 后绿。也就是说这条判据
在实现阶段**真的抓到过一次 A79 原症状**，不是写完代码补的摆设。

### 4. 静态门禁

```
$ .heagent/tmp/py311-venv-linux/bin/python -m ruff check src/heagent/agent/auto_resume.py tests/test_auto_resume_claim.py
All checks passed!
$ .heagent/tmp/py311-venv-linux/bin/python -m ruff format --check src/heagent/agent/auto_resume.py tests/test_auto_resume_claim.py
2 files already formatted
$ .heagent/tmp/py311-venv-linux/bin/python -m mypy src/heagent/agent/auto_resume.py
Success: no issues found in 1 source file
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_docs_links.py tests/test_frame_index_contract.py -q
8 passed in 4.17s
```

## Implementation Notes

- **锁粒度按 run（不按整批）**：临界区里包含 `resume()`（分钟级真执行）。整批一把锁会让「A 进程正在续
  run-1」把 B 进程**所有** run 的续跑一起挡掉、每次都白等一个超时；按 run 分文件后被挡下的只有同一个
  run —— 正好是 A79 描述的症状，不多不少。锁文件名 `<run_id>` 直接取快照 id（`RunStore` 保证是单段
  标识，`<base>/<run_id>.json`），不会带路径分隔符。
- **为什么锁根是 cwd 而不是 runs 目录**：`RunStore` 没有公开的路径访问器（`_base` 私有），而
  「一个 workspace 一个 `.heagent/` 运行时状态区」是既有约定（`goal/mutex.py` 的 `.heagent/goal.lock`
  同口径）。同一 workspace 里的 CLI 与 GUI/daemon 从同一个 cwd 启动 ⇒ 算到同一把锁。两个 cwd 不同但
  共享同一 runs 目录的进程**不共享**这把锁，这是刻意记录的边界（不去猜 runs 目录）。
- **为什么第一次判定与锁内判定用两个不同的判据函数**：`judge_auto_resume` 的入参是 sweep 当场返回的
  清单，它靠「不在清单里」承载「已收尾 / 无在途 / 心跳过期」三信号（AD-80-1），**不读**盘上的续跑痕迹；
  锁内只有盘面可依 ⇒ 必须用 `judge_closed_auto_resume`（与 E81-S04 的只读重算同一口径，
  `already_resumed` / `not_closed` / `in_flight_tool` 都由快照自己证明）。这不是重复判定，而是两个
  不同的证据面：清单证明「该续」，盘面证明「还没人续」。
- **为什么 `OSError` 要按「锁是否已拿到」分流**：`file_lock` 抢不到锁时抛 `OSError`，而标记写盘与
  `resume()` 内部也可能抛 `OSError`，两者处置相反（前者 `cross_process_claimed` 跳过、后者
  `resume_failed` 善后加前缀）。用 `held` 标志分流，避免给 `file_lock` 的异常类型打补丁（那会让
  「谁抛的」这一信息只在异常文案里，脆）。
- **为什么抢锁超时是 5s 而不是更短/更长**：被挡的一方是后台任务，5s 足够覆盖「另一进程正在写标记」这个
  毫秒级窗口；再长会让退出路径上的 `drain`（81.5，默认预算 5s）与它叠加成十几秒。真在续跑的一方持锁
  可能远超 5s，此时被挡方**快速失败**才是对的 —— 下一批 sweep 会再扫到这条 run。
- **取消早退（T5）**：`held=False` 时的 `CancelledError` 直接 `raise`。此前取消分支无条件记
  `cancelled_by_shutdown` 并摘标记，套在「连锁都没拿到」的场景上会写出「标记已落盘、续跑被打断」这种
  与事实相反的记录，而盘上其实一行痕迹都没有。
- **两进程用例为什么要自己造闸门**：`resume()` 若立即返回，后来者拿到锁时标记已在盘上、落
  `already_resumed`（也是正确行为，但走不到 `cross_process_claimed`）。要让「抢锁超时」这条路径**必然**
  被走到，胜者须持锁超过败者超时 ⇒ 假 `resume()` 卡在 release 文件上（约 2s），子进程里
  `AUTO_RESUME_LOCK_TIMEOUT = 1.0`。子进程经 `PYTHONPATH=<repo>/src` + `cwd=共享锁根` 启动，验证的
  是**真 flock 跨进程语义**，不是同进程模拟。
- **同进程持锁模拟（判据 1）为什么成立**：flock/msvcrt 的锁属于「打开文件描述」，同一进程再开一次同样
  会撞 —— 这正是 `file_lock` 在 goal 域能让 CLI×GUI 互斥的前提，故用同进程第二个 fd 持锁可以可靠地
  造出「另一持有者」。

## 收口审查（entry 级）

**审查方式**：与 81.5 同（本轮子 Agent 工具通道异常）⇒ 宿主直审两镜头并逐项附取证。

### R1 规格对账

| 票面要求 | 交付证据 | 结论 |
| --- | --- | --- |
| 「判定 → 占位 → 标记 → resume」整段跨进程互斥 | `_resume_all` 的 `async with file_lock(...)` 覆盖 二次确认→标记→公告→`resume()` 整段（`auto_resume.py:571-604`） | 已交付 |
| 复用 `heagent.pub.persist.file_lock` + `goal/mutex.py` 同构形态 | 直接复用 `file_lock`（POSIX flock / msvcrt，`to_thread` 卸载，advisory 随进程退出释放）；进程内 `asyncio.Lock` 未加，理由：`_claim` 已在抢锁前挡掉同进程竞争者 | 已交付（形态简化有理由） |
| 被挡方记 `cross_process_claimed` 并进 81.2 汇总行 | 判据 1 断言 `skipped=[<id>:cross_process_claimed]` + 汇总行逐字；注入 A 转红 | 已交付 |
| 进程内语义保留（`AUTO_RESUME_MAX_PER_PROCESS` / `_ATTEMPTED_RUN_IDS`） | 两处逐字未动（`git diff` 已核），`_claim` 仍在抢锁之前 | 已交付 |
| 锁粒度按 run 或整批，择一并在 docstring 写明理由 | `_claim_lock_path` docstring 三段理由；判据 4 机器钉住「不同 run 不同锁文件」；注入 C 转红 | 已交付 |
| 两进程并发集成测试（`subprocess` + 共享锁根） | `test_two_processes_resume_the_run_exactly_once`：两个真进程、共享 `cwd` 锁根与 runs 目录、`executions.log` 恰一行 | 已交付 |

### R2 守卫有牙

- 三次注入全部转红、三次复原 `sha256` 逐字节一致（见 `## Verification` 第 3 段）。
- 判据 2（锁内二次确认）**在实现阶段真的抓到过缺陷**：首版用 `judge_auto_resume` 做二次确认，
  该用例当场红（`executed` 非空 = 同一 run 被续两遍）⇒ 换成 `judge_closed_auto_resume`。这类
  「守卫先于结论存在」的判据比事后补的断言可靠得多。
- 两进程用例不是「同进程模拟巧合」：胜者持锁约 2s、败者 `AUTO_RESUME_LOCK_TIMEOUT=1.0` ⇒ 败者**必然**
  走超时分支；用 release 文件而非固定 sleep 收尾，避免机器慢时假红。
- 判据 1 用同进程第二个 fd 持锁：flock/msvcrt 以「打开文件描述」为单位，故同进程也能真撞
  （与 goal 域跨 CLI×GUI 互斥的前提同一个机制）。

### 发现与去向

| # | 严重度 | 发现 | 去向 |
| --- | --- | --- | --- |
| I1 | Info | `report.resumable` 与 `report.skipped` 可同时含同一条（锁外判定可续、锁内被判拒） | **刻意保留**：既有的 `already_attempted` / `max_per_process` / `snapshot_missing` 三条被拒路径同样两栏并存（81.2 口径）。只在 lock 路径上摘会让两处口径分叉，且没有任何读者依赖「两栏互斥」（`executed ⊆ resumable` 不受影响）。已在代码注释里写明，判据 2 用 `resumable == [run_id]` 把这个口径**钉住**，防后人当 bug 改回去 |
| I2 | Info | 跨 cwd 但共享 runs 目录的两进程不共享本锁 | 属记录边界（`AUTO_RESUME_LOCK_DIR` docstring + epic Notes Decision）：`RunStore` 没有公开路径访问器，猜 runs 目录会更糟；「一个 workspace 一个 `.heagent/`」是既有约定 |
| I3 | Info | 胜者持锁期间被 `drain`（81.5）取消时，锁在 `async with` 退出时先释放、再 shield 清理标记 | 顺序正确且 fail-closed：对方拿到锁重读时标记仍在 ⇒ 落 `already_resumed` 跳过；81.3 的判据已覆盖 shield 清理语义 |

**结论：通过**（Critical 0 / High 0 / Medium 0 / Low 0 / Info 3 均已有去处）。

