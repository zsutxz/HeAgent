---
title: "E88-S01 · 同一执行键只有一个持有者"
ticket: 1
status: built
baseline_revision: "bd8efaccc45fdc233998be647534369ccf047b9c"
---

# E88-S01 · 同一执行键只有一个持有者

<frozen-after-approval>

## Tasks & Acceptance

1. 修改 `src/heagent/engine/ledger.py`。开启文件锁后双实例 20 轮及双进程竞争每轮恰好一次成功，续租与完成交错时终态不回退。
2. 在 `tests/test_ledger_claim.py` 补充回归，验证目标行为与失败分支。外部环境验证按增量 PRD 单列。

## Verification

`python -m pytest -q tests/test_ledger_claim.py`

</frozen-after-approval>

## Implementation Notes

`python -m pytest -q tests/test_ledger_claim.py`（附 --tb=short，禁用缓存）。仅将 `src/heagent/engine/ledger.py` 还原到本条前版本，8 failed in 9.60s。恢复实现后 8 passed in 8.46s。

`python -m pytest -q tests/test_ledger_claim.py`（附 --tb=short，禁用缓存）。仅将 `src/heagent/engine/ledger.py` 临时注入回归（撤回修复或翻转判据），9 failed in 15.62s。恢复实现后 9 passed in 8.53s。

收口审查：通过。重复取消与写失败交错曾有 2 红，改为等待线程结束、记录错误并保留取消，复跑 11 passed。过期租约持有者隔离及锁原语取消边界需专项处理。

### 88.1 重开 · H1 / M3

按 AD88-1 先复现接管后迟到写入，再在原锁内校验代次，最后核对进程胜者与落盘。修复前新增用例首轮 8 failed，其中 6 项直接观测到文件变化，2 项缺少代次字段。

- H1 高。每次成功获取写入新 UUID，旧记录缺 `claim_id` 时沿用原语义。不可变上下文快照按实例身份和执行键隔离，优先于实例兜底。首次兜底续租绑定代次。接管后旧任务完成或失败返回当前运行记录，续租返回 `None`，三条路径均不写盘。无新增必填参数。
- M3 中。双实例和双进程各竞争 20 轮，双进程逐轮核对唯一获胜者及 JSON 中的键、状态和 `run_id`。覆盖同任务跨实例、同实例子任务接管、相同 `run_id`、旧格式、重试、续租与终态交错及缓存清理。
- 边界。终态清理当前上下文及实例映射，两者各限 4096 项。上下文发生淘汰后对缺失键禁用实例兜底，可能拒绝无法证明代次的写入。完全没有继承代次的上下文首次调用只能以该实例当前持有的代次为准。

最终验证使用 Linux Python 3.11，禁用 pytest 缓存并使用短回溯。`python -m pytest -q tests/test_ledger_claim.py` 为 22 passed in 11.02s。`python -m pytest -q tests/test_coverage_ledger.py tests/test_ledger_prune_locks.py tests/test_deferred_ledger.py` 为 38 passed in 6.84s。两个 Python 文件的 Ruff 检查和格式检查通过。

本次差异自审未发现遗留 Critical。环境无独立评审子代理，未执行独立多视角审查。保留 in-progress 和原基线，未 mark、提交或改写 progress.md。

### 88.1 独立审查后局部复现与修复

沿用已有未提交实现和冻结判据。修复前 `python -m pytest -q tests/test_ledger_claim.py -k 'non_owner or cancelled_terminal' --tb=no` 得到 12 failed, 3 passed, 27 deselected。普通竞争失败者、继承代次后竞争失败的子任务、终态清理并经 prune 重建后的旧任务各能改写三种操作。另三例为完成、失败、容错重建在重复取消时写盘成功却未释放缓存。写盘失败的三例保留原绑定。首轮修复后另测 `-k fallback_renewer_loses` 得到 1 failed, 43 deselected，证实兜底续租者也需与实际获取者区分。

- 通过弱引用识别实际获取成功的任务，保留同任务重复查询后完成的兼容性。竞争失败或终态释放后删除当前上下文代次，按实例和键禁止再借用实例缓存。禁用历史上限 4096，超限后该上下文关闭隐式兜底。新获取的绑定和显式交接仍可用。
- 终态写入成功后在锁内释放实例和当前上下文绑定。取消时先等待写线程，成功才释放，失败保留绑定并记录错误，继续传播取消。
- 双实例及 spawn 双进程各 20 轮，逐轮核对唯一成功及落盘。交错测试向另一实例传入有效代次，在首个写入前暂停并观察另一实例实际遇锁，续租先写和完成先写各 10 轮，独立读取终态。

Linux Python 3.11.18 最终验证结果如下。

- `python -m pytest -q tests/test_ledger_claim.py` 得到 44 passed in 9.65s。
- `python -m pytest -q tests/test_coverage_ledger.py tests/test_ledger_prune_locks.py tests/test_deferred_ledger.py tests/test_engine_p0.py::TestExecutionLedger tests/test_cron_once.py tests/test_file_locking.py --tb=short` 得到 62 passed in 5.98s。
- 两个 Python 文件的 Ruff 检查、格式检查通过。`mypy --cache-dir=/dev/null src/heagent/engine/ledger.py` 通过。pytest-asyncio 提示未设置默认 fixture loop scope。

局部自审边界：首次创建仍允许无历史的上下文经原实例兜底，以兼容 gather 父任务。显式 `claim_id` 是受信调用方的交接参数，失败结果也能读取当前代次，调用方必须检查 `acquired`。旧格式无代次记录保留兼容行为。未做独立复审。

写集外仍需处理 `src/heagent/cron/scheduler.py`，第 212 行忽略 `complete` 返回记录，失权后仍可能记成功、发布完成事件并删除一次性任务。应核对终态及获胜代次。`src/heagent/pub/persist.py` 文件锁获取和释放时取消的线程及描述符生命周期仍待专项核验。本次未修改上述文件、票状态或 progress，未提交。

### 88.1 重审 · 父任务隔离与写入取消

本节取代前文关于实例兜底和写任务完成判据的描述。冻结验收段、票树状态和原基线保持不变。

新增用例先在本轮修改前的实现上运行。`python -B -m pytest -p no:cacheprovider -q tests/test_ledger_claim.py -k 'wait_for or child_pruned or cancel_all' --tb=short` 得到 7 failed、44 deselected。

- 一个子任务已占用，父任务经 `wait_for(acquire())` 竞争失败。另一路由子任务取得过期租约，另一实例 prune 后再由子任务取得新代次。两路父任务分别调用 `heartbeat`、`complete` 和 `fail`，原实现六次都改写了文件。现在逐字节验证没有落盘变化，并检查续租返回 `None`，完成和失败返回当前记录，获胜方仍可交接完成。
- 在原子替换前用线程事件暂停续租，同时取消外层及其派生的 asyncio 任务。原实现提前放锁，另一实例写入 `COMPLETED` 后旧线程将其覆盖为 `RUNNING`。现在直接等待执行器 Future，保留上下文传播，首次和重复取消均等写入结束才退出临界区。测试在暂停期间探测文件锁，恢复后核对取消传播及最终磁盘记录。

**兼容性冲突仍需裁决。** 子任务中的 `ContextVar` 变更不会回传。父任务只给实例和键时，账本无法判断它拿到了 `gather` 中的获胜结果、只拿到了失败结果，还是仍在处理 prune 前的旧租约。空上下文续租者同样缺少代次证据。保留任意无绑定调用方的隐式回写会重新开放上述越权路径。

本轮按单持有者要求移除实例兜底和相应的拒绝历史。新格式记录只接受匹配的上下文代次或显式代次。原有三个兼容用例在此变更后确实失败，已改为验证空上下文拒写与显式续租、`gather` 父任务拒写与获胜方交接、继承续租者主动竞争失败后失权。专项通过不代表原有隐式跨任务兼容仍成立。旧格式无代次行为、公开签名与冻结验收要求保持原样。

可行路径如下。

1. 在同一任务中获取和回写，需要超时时可用 `asyncio.timeout` 包住直接 `await`。获取成功后创建续租子任务，沿用继承的上下文，无需新增必填参数。
2. 必须分任务时，先检查 `acquired`，再对每次写入传入获胜结果的 `record.claim_id`。代次可从失败记录读取，仅适用于受信调用方。若要求父任务继续无参回写，需要另行定义显式接收获胜租约的操作及调用方迁移，无法仅凭键自动推断授权。

Linux Python 3.11.18 验证均禁用 pytest 缓存和字节码写入。

- `tests/test_ledger_claim.py` 得到 51 passed，含双实例及双进程各 20 轮竞争。
- `tests/test_coverage_ledger.py tests/test_ledger_prune_locks.py tests/test_deferred_ledger.py tests/test_engine_p0.py::TestExecutionLedger tests/test_cron_once.py tests/test_file_locking.py` 得到 62 passed。
- `tests/test_window_reset.py -k 'ledger or lease or heartbeat'` 得到 8 passed、17 deselected。
- 两个 Python 文件的 Ruff 检查和格式检查通过，`python -B -m mypy --cache-dir=/dev/null src/heagent/engine/ledger.py` 通过。pytest-asyncio 仍提示默认 fixture loop scope 未设置。

未改写 Cron 失权处理或通用文件锁原语，前述写集外风险仍保留。未提交。

### 88.1 已批准重切任务与验收（AD88-6）

1. `src/heagent/engine/ledger.py` 在同键锁内先原子写独立代际凭证，再写执行记录并授权。prune 保留凭证。凭证损坏或两次写入之间中断时，旧代不得回写或重建。
2. `tests/test_ledger_claim.py` 验证接管再清理后旧代和无绑定任务被拒，本代自动绑定或显式交接可恢复并保留代次，无历史初始化仍可用。覆盖损坏、部分写入和取消。
3. `src/heagent/cron/scheduler.py` 与 `tests/test_cron_once.py` 验证只有本次获取的代次确认完成才记成功、发布完成事件和删除一次性任务。保留已完成任务的补清理路径。

### 88.1 重切验证（宿主已执行）

`python -m pytest -q tests/test_ledger_claim.py tests/test_cron_once.py tests/test_coverage_ledger.py tests/test_window_reset.py`

宿主重切验收 119 passed。`python .heagent/tmp/Goal-6/88.1/check.py` 分别关闭恢复代次和 Cron 完成代次比较，2 红与 1 红，复原后 2 和 4 绿。凭证独立保留，未实现回收。

## Verification（重切增量）

`python -m pytest -q tests/test_ledger_claim.py tests/test_cron_once.py tests/test_coverage_ledger.py tests/test_window_reset.py` 最终 121 passed。

`python -m pytest -q tests/test_ledger_prune_locks.py tests/test_deferred_ledger.py tests/test_engine_p0.py::TestExecutionLedger tests/test_cron_overlap.py tests/test_file_locking.py` 39 passed。

## Implementation Notes（重切结论）

首轮拒绝，已有代次记录丢失凭证时仍可能更新。已在变更和清理复核时拒绝并补两例，第二轮独立审查通过。若外部同时抹除记录与凭证，无法和无历史区分。独立凭证按键长期保留。
