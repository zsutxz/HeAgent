---
type: review
code: E80-R
epic: epic-80-crash-auto-resume
lenses: ["规格对账", "不变量与守卫反脆弱", "三镜头对抗（契约 / 并发 / 文档）"]
reviewed_at: 2026-11-29
head: 6a01a722
verdict: 有条件的通过（Critical/High 已当轮落改，Medium/Low 全部有去向，未闭合 0）
---

# E80 收口三审（单文档 · 三镜头）

> 三审形态沿用 2026-11-24 裁定：三镜头写进**同一份**报告，不拆 `-review-r1/r2/r3.md`。

## 范围

- **对象**：E80 全部 10 条 entry（80.1–80.10）的增量 = `git diff 17f4ac5a..6a01a722`（41 文件 / +4193 −…），
  外加本条收口轮的落改（审批/会话隔离、档位单真源、日志有界、R6 前缀补齐、两道守卫加固）。
- **判据来源**：epic 文件 `epic-80-crash-auto-resume.md`（R1–R8 / Outcome / 已知的 Done when / 13 条 Decision）、
  十份 plan 的 `<frozen-after-approval>` 与 `## Verification`、架构 spine
  `docs/Goal-5/architecture-crash-auto-resume/`（AD-80-1…7 / INV-1…7）。
- **本轮技能**：镜头一 `bmad-code-review`（规格对账口径）、镜头二「不变量 + 守卫反脆弱」、镜头三 `code_review`
  （对抗式 / 边界追踪 / 验证缺口）。三镜头用 `task_parallel` 在同一快照 `6a01a722` 上并行审读，宿主持有同一份
  已提交快照串行跑核验命令与注入反证。
- **实跑命令表**（宿主复跑，全部为落改后现值）：

| 命令 | 结果 |
| --- | --- |
| `pytest tests/test_auto_resume_{judge,scan,visibility,contract}.py tests/test_run_store_stale_running.py tests/test_config_catalog.py tests/test_fixtures_contract.py tests/test_events_jsonl.py tests/network/test_ws_event_contract.py tests/test_architecture_contracts.py tests/test_docs_links.py tests/test_frame_index_contract.py tests/test_deferred_id_registry.py tests/test_deferred_ledger.py -q` | **260 passed in 21.16s** |
| `pytest tests/test_auto_resume_{scan,visibility,contract}.py -q`（落改后焦点集） | **50 passed in 3.30s** |
| `pytest tests/test_deferred_id_registry.py tests/test_deferred_ledger.py -q`（台账 9 条 + 速读双向） | **16 passed in 4.40s** |
| `ruff check` / `ruff format --check`（改动 5 文件） | `All checks passed!` / `5 files already formatted` |
| `mypy src/heagent/agent/{auto_resume,run_lifecycle}.py` | `Success: no issues found in 2 source files` |
| `mkdocs build --strict` | exit 0，`^(WARNING\|ERROR)` 0 行 |
| `scripts/contract_snapshot.py --check` | 五份全 `[OK]` |
| `grep -ahE ' WARNING \[heagent\.agent\.auto_resume\] run_auto_resume ' logs/*.log` | **1 行**（真机承兑证据，两次实测不自增） |

## 镜头一 · 规格对账

`bmad-code-review` 口径：逐 entry、逐 Requirement、逐 `Done when` 三面对账，只判「是否真交付」与「结论是否有证据」。

- **10 条 entry 全部「已交付」**（票面 description / verify ↔ 实现 ↔ 判据三面对得上，无「只写文档无实现」）。
- **R1–R8**：7 条全覆（实现 + 判据），**R6 只有半边**——`superseded_by` / `cancelled` 两个旁路标记都**没有写入侧**，
  仓内只有测试手工塞 metadata 能造出「被取代 / 已取消」两种否决 ⇒ 生产里这两条否决恒不可达。已登记 A81（`frozen` +
  裁定指针），与 epic Decision 一致（F5/M8）。
- **`Done when` 5 条全部有可复跑证据**：① `test_run_store_stale_running.py` 19 passed 且 off 档无续跑；② 三信号组合表 +
  在途证据例；③ 事件黄金 + ws 契约 55 passed + 旧快照夹具走通续跑；④ 真机 `report` 档一行 WARNING + 终态 `failed`
  （`logs/heagent-20261129-145220.log:22`，见 80.7 plan）；⑤ `trigger="auto"` / `resumed_from_iteration` / 失败前缀 / 三条 gap
  进台账。
- **发现**：Critical 0 / High 0 / Medium 3 / Low 5。

## 镜头二 · 不变量与守卫反脆弱

- **INV-1…7 + AD-80-7 全部有真判据**，未发现恒真断言：off 档「零构造 + 零日志 + 无标记」有三例、INV-3 有「收尾后盘面无
  RUNNING 仍取到候选」、INV-5 有磁盘真值逐项相等、AD-80-7 的事件面判据带**阳性控制**（同抽取器必须在 `message_ports.py`
  检出 `run_resumed`）+ 发射面上界。
- **跨产物一致性**：`docs/frame/agent.md` 的拒绝面 9 项 ↔ `REASON_*` 常量逐项相等（本轮新增判据固化）；
  `Settings` 两键默认值 / `.env.example` / `docs/frame/config.md` 三处一致；`whitelist()` 实测 58；
  `docs/framework.md:506` frame 索引含「自动续跑」；台账四处计数自洽（9 条）。
- **守卫有牙**：8 条注入反证（下表）全部转红并逐字节复原。
- **发现**：Critical 0 / High 0 / Medium 3 / Low 5。

### 注入反证表（宿主串行实跑）

| # | 注入内容 | 期望转红的用例 | 实测 |
| --- | --- | --- | --- |
| ① | `clone_loop_for_resume` 改回 `engine=loop.engine`（审批面随迁） | `test_clone_isolates_approval_and_session` | **红**（exit 1），复原 sha 一致，复原后绿 |
| ② | 克隆改回 `session=loop.session` | 同上 | **红**，复原一致 |
| ③ | `_schedule_auto_resume` 分派改回按形参 `mode` | `test_dispatch_follows_the_scanner_mode_not_the_argument` | **红**，复原一致 |
| ④ | `docs/frame/agent.md` 拒绝面删 `judge_error` 一项 | `test_documented_reject_reasons_match_the_code` | **红**，复原一致 |
| ⑤ | `AUTO_RESUME_MODES` 加第四档 `dry_run` | `test_auto_resume_modes_match_the_settings_literal` | **红**，复原一致 |
| ⑥ | `engine/container.py` 顶部加 `from heagent import agent` | `test_engine_never_imports_the_agent_layer` | **红**（旧实现实测**不红**，本轮已修守卫），复原一致 |
| ⑦ | 去掉 `_exc_brief` 的截断分支 | `test_error_brief_is_bounded` | **红**，复原一致 |
| ⑧ | 删掉 `_resume_all` 的 `_record_failed_before_start` 调用 | `test_failure_before_the_run_loop_still_gets_the_prefix` | **红**，复原一致 |

## 镜头三 · 三镜头对抗（契约 / 并发 / 文档）

`code_review` 口径：对抗（默认假设有问题，≥10 条）+ 边界追踪（沿真实调用链）+ 验证缺口（声称通过但没证据）。

**两条 High 都出在「E80 让 resume 与前台 run 同进程并发」这条新面上**，也正是测试视野之外的部分：

1. **HIGH · 后台续跑继承交互式审批**：`clone_loop_for_resume` 原样共享 `engine`，而 CLI 装配期会往 engine 里塞
   `ConsoleApprovalHandler` ⇒ `resume` 档在 CLI 进程里续跑一条已崩溃 run 时，命中 `APPROVAL_REQUIRED` 工具会把
   `[approval] Tool 'x' requires approval … Allow? [y/N]` 打到用户正在交互的终端，且提示里**没有 run 标识**
   ⇒ 用户可能把 `y` 送给上一轮崩溃的 run。**处置 = 已落改**：克隆走 engine 浅投影 + `approval_handler=None`
   （`APPROVAL_REQUIRED` 落既有「未注入 handler = 等同阻断」路径，fail-closed），模板 engine 逐字段不变（阳性对照在判据里）。
2. **HIGH · 会话被并发放大**：克隆原样共享 `session`，而 `resume` 路径以 `session.save(base=None)` **整份覆写**会话文件
   （既有缺陷 A80）⇒ 后台续跑会写掉前台**正在进行**的会话历史（不再是 A80 原文那种「事后回看才发现」）。
   **处置 = 已落改**：克隆传 `session=None`（自动续跑不拥有会话文件，完整消息仍在 run 快照里），A80 的正文同步写明
   「自动续跑侧已隔离，剩余面仅手工 `resume()`」。
3. **MEDIUM · 档位双真源**：`scan_once` 的日志用 `self.mode`、分派用形参 `mode`，只在唯一调用点碰巧一致
   ⇒ 第二个调用点写错档位会「静默不执行 + 零日志」。**处置 = 已落改**（分派与日志都按 `scanner.mode`，形参只服务
   off 早退）+ 判据 ③。
4. **MEDIUM · 逐 run 失败行整段落异常原文**（可能夹快照字段 / 模型输出片段）。**处置 = 已落改**（`_exc_brief`
   截断到 200 字符）+ 判据 ⑦ + docs 写明两类行字段面。
5. **MEDIUM · R6 的 `error` 前缀对「进 `run()` 之前就失败」不可达**（`build_resume_state` 抛错时没有 run 生命周期，
   `on_run_failed` 没机会加前缀，盘上留「带标记无前缀」形态，事后人工 `resume()` 还会被误标 `trigger="auto"`）。
   **处置 = 已落改**：新增 `_record_failed_before_start`（补前缀 + 摘标记）+ 判据 ⑧。
6. **MEDIUM · 取消/退出路径的标记残留 + 无 shutdown 取消/超时**：`CancelledError` 直穿两处清理点；进程退出时后台任务
   被硬杀、下次 sweep 会再收尾再续跑（额度按进程重置）。修法约束：取消中的任务再 `await` 会二次取消，需要 `shield`。
   **处置 = 新 A82**（台账 `active`，`docs/frame/agent.md` 的「取消路径不摘」段已指向它）。
7. **MEDIUM · `resume` 档被拒候选零日志 + `report` 档清单不可重算**（后者：被收尾快照此后恒 FAILED，那段日志只有一次机会，
   无 CLI/HTTP 只读入口可重出）。**处置 = 新 A83**。
8. **MEDIUM · `sweep` 与 `prune_runs` 的顺序依赖**：既陈旧又超保留期的 running 会先被 prune 删掉，连 FAILED 都不写、
   也不进清单 ⇒ `resume` 档静默漏续。**处置 = 新 A84**。
9. **MEDIUM · 同进程 workspace 无互斥**（后台续跑与前台 run 共用 `registry` / `guard` / `executor`，可同时改同一批文件）。
   **处置 = 并入 A79**（扩写为「跨进程 claim + 同进程 workspace 互斥」）。
10. **MEDIUM · `cancelled` 写侧未登记**（epic Decision 说「落盘形态进 open-items」，实际只登记了 `superseded_by`）。
    **处置 = A81 扩写**为「两个旁路标记均无写侧」，与 80.4 的裁定指针一致。

Low 级共 15 条：9 条当轮落改（conftest 清 `_AUTO_RESUME_TASKS`、`AUTO_RESUME_MODES` 跨域判据、拒绝面跨产物判据、
`submit` docstring 与实现对齐、`_judge_into` 把 `load` 挪进 try、`clone_loop_for_resume` 声明三处刻意不随迁、
`resumed_from_iteration` 的对外口径、两份 plan 数字复核、`docs/frame/engine.md` 口径记录）、6 条记录不改（见「落改清单」）。

**发现**：high 2 / medium 10 / low 15 —— High 全部当轮落改，Medium 5 条落改 + 5 条落台账/并入已有项，Low 9 条落改 + 6 条记录。

## 落改清单

> 闭环门口径：每条发现给**层内去向**，且「未闭合 0」。

| # | 严重度 | 发现（多镜头命中标 ⭑） | 去向 |
| --- | --- | --- | --- |
| H1 | high | ⭑ 后台续跑继承 `ConsoleApprovalHandler`（审批串台，无 run 标识） | **已落改** `auto_resume.py::clone_loop_for_resume`（engine 浅投影 + `approval_handler=None`）+ `test_clone_isolates_approval_and_session` + `docs/frame/agent.md` 组件表行 |
| H2 | high | ⭑ 克隆共享 `session` ⇒ `save(base=None)` 写掉前台正在进行的会话 | **已落改** `session=None` + 同上判据 + A80 正文写明「自动续跑侧已隔离」 |
| M1 | medium | ⭑ 档位双真源（日志用 `self.mode`、分派用形参） | **已落改** `run_lifecycle._schedule_auto_resume` 按 `scanner.mode` 分派 + `test_dispatch_follows_the_scanner_mode_not_the_argument` + docs |
| M2 | medium | ⭑ 逐 run 失败行整段落异常原文 | **已落改** `_exc_brief(limit=200)` + `test_error_brief_is_bounded` + docs 两类行字段面 |
| M3 | medium | R6 前缀对「进 `run()` 前失败」不可达 + 标记残留 | **已落改** `_record_failed_before_start` + `test_failure_before_the_run_loop_still_gets_the_prefix` |
| M4 | medium | ⭑ 取消/退出路径标记残留 + 无 shutdown 取消/超时 | **新 A82**（`active`，含修法约束「取消中再 await 需 shield」）+ docs 指向 |
| M5 | medium | ⭑ `resume` 档被拒候选零日志 + `report` 档清单不可重算 | **新 A83**（`active`） |
| M6 | medium | `prune_runs` 先于 `sweep` ⇒ 陈旧 running 可能被静默删除 | **新 A84**（`active`） |
| M7 | medium | 同进程与前台 run 共用 workspace 无互斥 | **并入 A79**（正文扩写为「跨进程 claim + 同进程 workspace 互斥」） |
| M8 | medium | ⭑ `cancelled` 写侧未登记（与 A81 不对称） | **A81 扩写**为「两个旁路标记均无写侧」，裁定指针不变 |
| M9 | medium | ⭑ E80 自带 AST 导入守卫对 `from heagent import agent` 假绿 | **已落改** `_imported_modules` 展开别名形式 + `test_import_guard_sees_the_from_package_form` + 注入反证 ⑥ |
| M10 | medium | 并发面零判据（恰好藏住两条 high） | **已落改（部分）**：克隆面隔离判据（①②）已落；真「前台 run + 续跑 run 同时跑」的场景随 A82 的取消/退出面一并做 |
| L1 | low | `tests/conftest.py` 未清 `_AUTO_RESUME_TASKS`（跨例串味） | **已落改**（fixture 收尾 `clear()`） |
| L2 | low | ⭑ `AUTO_RESUME_MODES` 与 `Settings` Literal 只单向守卫 | **已落改** `test_auto_resume_modes_match_the_settings_literal` |
| L3 | low | ⭑ 文档拒绝面枚举无跨产物判据（删一项无用例转红） | **已落改** `test_documented_reject_reasons_match_the_code` |
| L4 | low | `submit` docstring 说「占位与投递之间没有 await」，实现是「`_claim` 原子」 | **已落改**（docstring 改成 `_claim` 口径 + 告诫别挪） |
| L5 | low | `_judge_into` 的 `run_store.load` 在 `try` 之外 ⇒ 读盘抛错会掉整批 | **已落改**（`load` 挪进 `try`，与 `snapshot_missing` 同分支） |
| L6 | low | `steering_callback` / `follow_up_callback` 未搬无注释（对称破缺无解释） | **已落改**（`clone_loop_for_resume` docstring 点名三处刻意不随迁） |
| L7 | low | `resumed_from_iteration` 在手工 resume 后仍留在快照，外部读者易误读 | **已落改**（`_clear_auto_resume_mark` 补对外口径） |
| L8 | low | 两份 plan 的 Verification 数字陈旧（s03 记 32 实为 34、s04 记 9 实为 12） | **已落改**（两份 plan 追加「三审复核」行，不改历史表） |
| L9 | low | 快照在判定后消失时仍先打「正在续跑」公告再报 `resume_failed` | **记录不改**：只在并发 `prune` 下可达（A84 同族），默认关档不触发；改它要动公告时序，收益低于风险 |
| L10 | low | 清单序三处措辞（发现序 / 升序 / 遍历序） | **记录不改**：三者当前等价（`list_runs` 用 `sorted(stem)`）且排序有测试；改成符号锚属文档风格轮 |
| L11 | low | 「纯函数不读时钟」是文本锚守卫（只挡三种字面写法） | **记录不改**：该例已用「两次调用结果相同」作行为判据，文本锚只是补充 |
| L12 | low | 票面 `write_set` 未回填 `exception_types.json` | **记录不改**：票面只读；plan 已明写该越界由机器派生重生成，回填等于绕过 Step 06 重切 |
| L13 | low | ⭑ `Done when` 第 5 条写「两条 gap」，实交三条 | **记录不改**：`Done when` 是冻结段；台账三条齐备，偏差记在本报告与 `progress.md` |
| L14 | low | 证据等级（R5 旧快照走手工路径 / 事件判据是源码扫描 / 关档等价只到 INFO 文案） | **记录不改**：三条均已在各自 plan 的 Implementation Notes 写明边界，非「声称通过但无证据」 |
| L15 | low | 探针副本残留在 `.heagent/tmp/`（旧版 `auto_resume.py` 拷贝） | **记录不改**：gitignored，且 `src/` 的守卫只扫 `src/` |

**未闭合计数**：0（H1–H2、M1–M3、M9–M10、L1–L8 已落改；M4–M8 落台账/并入台账；L9–L15 记录不改并给理由）。

## 结论

- 镜头一（规格对账）：**有条件的通过** —— C0 / H0 / M3 / L5；3 条 Medium 与 5 条 Low 全部有去向。
- 镜头二（不变量与守卫反脆弱）：**有条件通过** —— C0 / H0 / M3 / L5；8 条注入反证全红并逐字节复原。
- 镜头三（三镜头对抗）：**有条件通过** —— high 2 / medium 10 / low 15；两条 high 与本轮全部落改的 Medium 都已有判据。
- **总计**：Critical 0 / High 2（均已落改）/ Medium 16（10 条落改或扩写台账、6 条落台账/并入）/ Low 25（15 条落改、10 条记录），
  **未闭合 0** ⇒ 本 epic 收口判据满足，可进 Step 08。
- 一句话风险面：E80 的第一期形态（`report` 档）在默认关与 report 档下都已实证可用；`resume` 档的**并发面**（审批、会话、
  workspace 互斥、取消/退出）是本轮把两条 high 挡下来的地方，剩余面由 A79 / A82 / A83 / A84 承接，落地前不建议在 CLI 交互进程里开
  `RUN_AUTO_RESUME_MODE=resume`。
