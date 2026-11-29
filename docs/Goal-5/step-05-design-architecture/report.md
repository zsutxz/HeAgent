# Step 05 · 架构设计（design-architecture）

- goal：`Goal-5`；epic：`E80`
- 执行角色：`bmad-architecture`
- 输入：`brief.md` 信封（R1–R8）、`step-03`（AC1–AC12）、`step-04`（PRD / E80）
- 产物：`docs/Goal-5/architecture-crash-auto-resume/architecture-crash-auto-resume.md`
- 采纳：E80 的 `sources:` 已加该 spine（`epic-80-crash-auto-resume.md`）

## 决策清单（7 条 AD）

- AD-80-1 三信号判定权归 engine（agent 只认 sweep 返回的 id 清单）。
- AD-80-2 判定/扫描住 agent 层，engine 只改返回形态（守 `engine ↛ agent` 红线）。
- AD-80-3 触发点沿用 `run_lifecycle.py:171`，后台 task fire-and-forget（不阻塞当前新 run）。
- AD-80-4 fail-closed 在途工具证据门（默认拒，宁可漏报）。
- AD-80-5 幂等靠既有 `run_id:call.id` 缓存，不做工具白名单、不承诺工具级幂等。
- AD-80-6 单一执行者只用进程内状态（已续集合 + 二次 `load` 复核），不引入 claim。
- AD-80-7 可见性只走既有通道（`details.trigger="auto"` + `metadata["resumed_from_iteration"]` + `run_auto_resume` WARNING；失败 `error` 前缀）。

## 接口与配置（要点）

- `close_stale_runs_once() -> list[str]`（本次收尾的 run_id，发现序、去重；`_runs_stale_closed` 单闸仍在容器内）。
- `judge_auto_resume(snapshot, messages, *, superseded_by) -> AutoResumeVerdict`（纯函数、无 I/O、不读时钟）。
- `AutoResumeScanner.scan_once()`（`report` 档）/ `.submit()`（`resume` 档）；`run_lifecycle._schedule_auto_resume()` 为唯一投递点，`off` 时不构造 scanner。
- 配置：`run_auto_resume_enabled: bool = False`、`run_auto_resume_mode: Literal["off","report","resume"] = "off"`；上限常数 `AUTO_RESUME_MAX_PER_PROCESS = 1`。

## 不变量（7 条 INV）

- INV-1 关档逐字等价（收尾集合/日志/终态/`error` 文案）。
- INV-2 依赖方向（`engine/` 不出现 `heagent.agent` 与 resume 语义）。
- INV-3 只吃 sweep 产出（不二次扫盘）。
- INV-4 在途证据默认拒。
- INV-5 契约零破坏（不新增 kind / 不改 `SCHEMA_VERSION` / 不加 `RunStatus` 值 / 不复用 `run_resumed` / 快照不加必填字段）。
- INV-6 进程内单执行者。
- INV-7 一次上限、失败即止。

## 刻意留开（5 条）

- 跨进程 claim/租约（只登记 gap）；resume 的 `session.save(base=None)` 覆盖（只登记）；取消终态的存储形态（Step 06 建票）；`report` 清单是否上暴露面；在途证据门命中率实测（是否加观测票）。

## 遗留决策（交 Step 06）

- 是否为「取消态可判定」单独建一条 spike/entry（spine 只要求「能判就读到、判不到跳过」）。
- 是否为「在途证据门命中率」加观测票（默认拒可能使自动续跑几乎不触发）。
