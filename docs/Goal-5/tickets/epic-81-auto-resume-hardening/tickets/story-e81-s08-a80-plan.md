---
title: "E81-S08 · 续跑会话落盘语义复核与实施（A80）"
ticket: 8
ref: 81.8
code: E81-S08
epic: epic-81-auto-resume-hardening
risk: high
hitl: false
covers: ["R3"]
baseline_revision: cff97a4497baca8f243b54e725ff382877f1b52d
status: built
---

# E81-S08 · 续跑会话落盘语义复核与实施（A80）

先复核、后实施：A80 的原描述是「续跑以 `session.save(base=None)` 整份覆盖会话文件」。复核结论是
**默认路径不复现**（`resume()` 不传 `session_id`），残存风险只剩「有调用方同时给 `session_id` 与
`_resume`」这一个方向。形态取 **②「续跑不拥有会话文件」**，落点是 `run()` / `run_stream()` 入口处的
唯一 fail-closed 屏蔽点，使整份覆写在续跑路径**结构上不可达**。

## Tasks & Acceptance

- [x] **T1** `src/heagent/agent/run_lifecycle.py`：新增模块级 `mask_session_id_on_resume(session_id, resume)`，
      非续跑/无会话时原样返回（零行为变化），续跑且带 `session_id` 时返回 `None` 并记一条 WARNING。
- [x] **T2** `src/heagent/agent/loop.py`：`run()` 与 `run_stream()` **对称**接上屏蔽（各一行）；补导入；
      `run()` / `run_stream()` 的 `session_id` 说明与 `resume()` / `resume_stream()` 的 docstring 同步写明
      「刻意不传 `session_id`」。
- [x] **T3** `src/heagent/agent/resume_runtime.py`：模块 docstring 末尾补「续跑不写会话文件；落点 = run 快照 +
      事件流」。
- [x] **T4** `tests/test_agent_loop.py`：`ResumeOwnsNoSessionFile` 三例 —— `resume()` 不写会话；
      `run()` 屏蔽 + 恰一条 WARNING；`run_stream()` 同口径（对称侧判据，见下「实现期追加」）。
- [x] **T5** `tests/test_auto_resume_visibility.py`：`test_auto_resume_owns_no_session_file` —— 克隆不随迁
      `session`，且一次真自动续跑后会话目录仍为空。
- [x] **T6** 本 plan 落盘（复核结论、Code Map、门禁实测、注入反证表）。

**映射到 R3**：R3 给的是二选一（「若续跑写会话则按 run 段追加」/「若不写则文档写明落点」）。本 entry
取后者并在代码里加了 fail-closed 约束 ⇒ R3 的「续跑不以整份覆盖方式写会话」由**结构不可达**保证，
而不是靠调用方自觉；「续跑内容去哪看」的落点成文在 `resume_runtime` 与 `mask_session_id_on_resume`
的 docstring 里（`docs/frame/agent.md` 的对外口径归 E81-S09，本 entry 写集不含 `docs/`）。

**不做**（各自有理由，不是漏项）：

- **不做形态①**（让续跑写会话、按 run 段追加）：需要新增一套「按 run 段追加」的落盘机件，改动落在
  **全 run 共享**的持久化主路径（`persist_and_cache` → `SessionStore.save`）上，风险与收益不匹配。
  形态②下 `docs/frame/agent.md` 现有一句「自动续跑侧已由『克隆不共享 session』兜底」逐字仍为真，
  形态①会让它变假。
- 不改 `judge_*` 判定器（8 条拒绝理由逐字不动）、不新增 `RunEventKind` / `RunStatus` 值、不改
  `SCHEMA_VERSION`、不改快照格式。
- 不碰 `docs/`、`_bmad-output/`、`docs/Goal-5/progress.md`、`tickets.toml`（E81-S09 收口）、
  不动 `src/heagent/agent/auto_resume.py`（克隆的 `session=None` 只作为判据被钉住，实现不改）。
- 不加配置键、不加新依赖、不改默认关等价性（`off` 档零构造零日志）。

## 复核结论（A80）

### 结论三条

1. `AgentLoop.resume()` / `resume_stream()` 调 `self.run(...)` / `self.run_stream(...)` 时**不传** `session_id`
   （`src/heagent/agent/loop.py:313`、`:329` 附近的调用行），因此 `persist_and_cache` 的
   `if loop.session and session_id`（`src/heagent/agent/run_lifecycle.py` 末段）为假 ⇒ 续跑**不写**会话文件，
   既不覆盖也不追加。台账原描述的「`session.save(base=None)` 整份覆盖」在默认路径**不可复现**。
2. 残存风险**只有一个方向**：`_ResumeState` 是 `run()` 的公开形参，任何调用方都能让 `session_id` 与
   `_resume` 并存；此时收尾就是 `save(base=None)` **整份覆写**，磁盘上同一 session 的既有轮次一条不剩
   （合并基线 `AgentState.session_base` 在续跑路径恒 `None` —— `init_or_resume` 的恢复分支不读会话）。
3. 故形态②的屏蔽点必须落在**入口**（`run()` / `run_stream()`），不能只靠「`resume()` 自己不传」：前者把
   覆盖风险从「靠调用方自觉」变成「结构上不可达」，后者只是当前恰好没传。

### 我亲自跑的复现（脚本 `.heagent/tmp/Goal-5/81.8/repro_a80.py`，一次性、不入仓）

命令：

```
cd /workspace
.heagent/tmp/py311-venv-linux/bin/python .heagent/tmp/Goal-5/81.8/repro_a80.py
```

输出（**改动前**的代码，即 `cff97a44` 原样）：

```
[resume] answer='done' status=completed
[resume] SessionStore.save 调用次数 = 0 明细=[]
[resume] 会话文件字节未变 = True（442 → 442 bytes）
[risk] 传 session_id + _resume ⇒ save 调用 = [('sess-a80', 2)]
[risk] 覆盖前含既有轮次 'old ans' = True
[risk] 覆盖后含既有轮次 'old ans' = False；含续跑消息 'crashed' = True
```

读法：

- 前两行 = 结论 1（`resume()` 零 `save` 调用、会话文件逐字节不变）；
- 后三行 = 结论 2（把 `session_id` 与 `_resume` 一起递给 `run()` ⇒ 真发生了一次 `save(base=None)`，
  既有轮次 `old ans` 消失、只剩续跑段的 2 条消息）—— 这正是屏蔽点要堵的那条路。

## Code Map

| 文件 | 符号 | 作用 / 规模 |
| --- | --- | --- |
| `src/heagent/agent/run_lifecycle.py` | `mask_session_id_on_resume`（:170-196） | 唯一屏蔽点实现：`resume is None or session_id is None` 时原样返回（零行为变化），否则 WARNING + `None`。约 28 行（含 docstring 的三段理由）。 |
| `src/heagent/agent/loop.py` | 导入行 :62 | 从 `run_lifecycle` 的既有导入块引入 `mask_session_id_on_resume`。1 行。 |
| `src/heagent/agent/loop.py` | `run()` :265 | `session_id = mask_session_id_on_resume(session_id, _resume)`。1 行（+ docstring 1 行）。 |
| `src/heagent/agent/loop.py` | `run_stream()` :293 | 同一行的对称侧（`agen = stream_run(...)` 之前）。1 行（+ docstring 3 行）。 |
| `src/heagent/agent/loop.py` | `resume()` / `resume_stream()` docstring :310 / :323 | 各补一条「刻意不传 `session_id`」的流程项。2 + 2 行。 |
| `src/heagent/agent/resume_runtime.py` | 模块 docstring :8-9 | 「续跑不写会话文件；落点 = run 快照 + 事件流」。3 行。 |
| `src/heagent/agent/auto_resume.py` | `clone_loop_for_resume` 的 `session=None` 注释（:713-717） | 宿主裁定越界（写集已扩）：把「resume 以 `save(base=None)` 整份覆写」旧前提改成「入口屏蔽 + 克隆不共享两层」并点名续跑内容落点。`+5 / -3`。 |
| `docs/frame/agent.md` | clone 行 / 新增「续跑内容的落点」段 / 已知缺口 A80 句 | 宿主裁定越界（写集已扩）：R3「若不写须在文档写明」的对外成文。`+10 / -3`。 |
| `tests/test_agent_loop.py` | `_seed_session` / `_manual_resume_state` / `_tmp_engine` / `_ignoring_warnings`（:921-965） | 四个夹具助手：造已有轮次的会话并取基线字节；造「调用方主动带 `_resume`」的状态；给用例一个指向临时目录的 engine（不往真实 `.heagent/runs` 写）；过滤屏蔽 WARNING。 |
| `tests/test_agent_loop.py` | `TestResumeOwnsNoSessionFile`（:967-1069） | 三例：`resume()` 不写会话（含「零屏蔽 WARNING」+ `final_answer` 可定位）/ `run()` 屏蔽 / `run_stream()` 屏蔽。 |
| `tests/test_auto_resume_visibility.py` | `test_auto_resume_owns_no_session_file`（:708-743） | 克隆不随迁 `session`（本用例的牙）+ 真自动续跑后会话目录为空（结构性兜底取证，不独立成立）。 |

净改动（`git diff --numstat`）：源码 `+48 / -3`、测试 `+199 / -1`、docs `+10 / -3`、票树与 epic Notes `+20 / -1`；
另加未跟踪的 plan 与本文件。

## Verification

实现轮（子会话）实跑，宿主在收口轮**全部复跑**（工作树 = `cff97a44` + 本 entry 改动）：

| 命令 | 结果（宿主收口轮实测） |
| --- | --- |
| `pytest tests/test_agent_loop.py tests/test_auto_resume_visibility.py -q` | **72 passed**（`3.39s`–`5.57s`，多轮一致） |
| `pytest tests/test_auto_resume_scan.py tests/test_auto_resume_contract.py tests/test_auto_resume_cancel.py tests/test_session_resume.py -q` | **45 passed** |
| `pytest tests/test_auto_resume_claim.py tests/test_auto_resume_drain.py tests/test_auto_resume_judge.py tests/test_architecture_contracts.py tests/test_docs_links.py tests/test_run_store_stale_running.py -q`（相邻回归） | **93 passed** |
| `pytest tests/test_docs_links.py tests/test_frame_index_contract.py tests/test_auto_resume_contract.py tests/test_auto_resume_visibility.py tests/test_agent_loop.py -q`（文档同步后） | **96 passed** |
| `ruff check <源码 4 + 测试 2 文件>` | `All checks passed!` |
| `ruff format --check <同 6 文件>` | `6 files already formatted` |
| `mypy src/heagent/agent/{loop,run_lifecycle,resume_runtime}.py` | `Success: no issues found in 3 source files` |
| `mkdocs build --strict`（改了 `docs/frame/agent.md` 后） | **exit 0 / 0 WARNING**（落 `.heagent/tmp/Goal-5/81.8/mkdocs.log`） |
| 副作用核查 | 三个新用例单跑前后 `.heagent/runs` 文件数不变（`12447 → 12447`）⇒ 不再往真实运行区写快照 |

行尾/编码核查（逐文件字节检查）：改动文件 `crlf=0` / 无 BOM / 末行有换行。

## Implementation Notes

### 为什么屏蔽点放入口而不是只靠「`resume()` 不传」

`resume()` 不传是**现状**、屏蔽是**约束**。前者只在没有第二个调用方时成立；后者让
`persist_and_cache` 在续跑路径**永远**拿不到 `session_id`，覆盖因此不可达。代价是当调用方真的传了
`session_id` 时会看到一条 WARNING（含 `session_id` 与 `run_id`）——刻意不静默，因为那正是「本会写掉
别人会话」的那一次。

### 注入反证表

注入纪律：**改一行 → 跑一条 → 立刻复原 → 复跑确认**。三次注入后 `git diff --stat` 只剩预期 5 个文件。

| # | 注入方式 | 实测结果 | 复原方式 | 复原后 |
| --- | --- | --- | --- | --- |
| ① | 删掉 `loop.py:265`（`run()` 的 `session_id = mask_session_id_on_resume(...)`） | `test_run_masks_session_id_when_resuming` **passed → failed**（`assert 0 == 1`，WARNING 一条也没有；会话文件被整份覆写） | 把该行按原样写回 `return await execute_run(...)` 之前 | `-k "resuming or resume_does_not_write"` **3 passed** |
| ② | `resume()` 改成传 `session_id=snapshot.context.session_id` | **仍 passed** —— 屏蔽点把它吸收了（这正是「结构不可达」的直接证据：单靠调用方传参已无法造成覆盖）。补第二步：① 再加上把 `mask_session_id_on_resume` 首行改成 `return session_id`（撤掉屏蔽）⇒ `TestResumeOwnsNoSessionFile` **3 passed → 3 failed**，`test_resume_does_not_write_the_session` 的报错为 `AssertionError: 续跑写了会话文件（R3 形态②：续跑不拥有会话文件）` | 两处各自回退：`resume()` 回到不传 `session_id`；`mask_session_id_on_resume` 恢复 `if resume is None or session_id is None: return session_id` | `-k "ResumeOwnsNoSessionFile"` **3 passed** |
| ③ | `auto_resume.py::clone_loop_for_resume` 的 `session=None` → `session=loop.session` | `test_auto_resume_owns_no_session_file` **passed → failed**（`AssertionError: 克隆随迁了 session：后台续跑会写掉前台正在进行的会话`） | `session=loop.session,  # 注入 ③` 改回 `session=None,` | `-k "owns_no_session"` **1 passed**；`git diff --stat` 里 `auto_resume.py` **不在**清单内 |

② 的读数要照实说：**单独**注入「`resume()` 传 `session_id`」不再能打红任何用例，因为入口屏蔽已经是
第一道闸；要打红必须同时撤掉屏蔽。这不是判据太弱，而是形态② 生效后的预期形状 —— 屏蔽点自己的判据是
`test_run_masks_session_id_when_resuming`（注入 ① 打红）。

③ 同理：单独让克隆随迁 `session` 也不会真的写盘（入口屏蔽仍在），所以该用例是用
`cloned.session is None` 这条**不变量断言**先挡住，配「会话目录仍为空」作第二道取证。两层各自独立，
去掉任一层都由另一层的用例报出来。

### 实现期追加（相对任务书 T4 的一处扩张，需宿主追认）

任务书 T4 只要求两例（`resume()` 不写会话 + `run()` 屏蔽）。但 T2 明确要求 `run()` / `run_stream()`
**对称**，而只测 `run()` 时「删掉 `run_stream()` 的那一行」不会打红任何用例 ⇒ 加了一例
`test_run_stream_masks_session_id_when_resuming`（同夹具、同断言形态）。若宿主认为越界，删该例即可，
其余改动不依赖它。

### 未覆盖面（如实登记，不在本 entry 写集内）

- `docs/frame/agent.md` 的对外口径（「续跑内容去哪看」）与 `_bmad-output/open-items.md` 的 A80 改写
  归 **E81-S09**；本 entry 只在代码 docstring 里落了同一句话。
- 真机上「调用方传 `session_id` + `_resume`」这一形态没有生产调用点（`resume()` / 克隆都按裁定不传），
  故 WARNING 只在人为注入时可见，属预期。

### 实现期追加（相对任务书 T4 的一处扩张，宿主已追认）

任务书 T4 只要求两例（`resume()` 不写会话 + `run()` 屏蔽）。但 T2 明确要求 `run()` / `run_stream()`
**对称**，而只测 `run()` 时「删掉 `run_stream()` 的那一行」不会打红任何用例 ⇒ 加了一例
`test_run_stream_masks_session_id_when_resuming`（同夹具、同断言形态）。**宿主已追认**：这是对称侧的
唯一守卫，删掉就等于流式入口裸奔。

## 收口审查（entry 级，宿主 + 只读子会话）

只读子会话按 `R1 规格对账` / `R2 守卫有牙` 两镜头审读（不改文件、不跑门禁），宿主串行复核每条发现并落改。
计数：**C 0 / H 0 / M 3 / L 3 / Info 2**，全部当轮落改或升层，**未闭合 0**。

| # | 严重度 | 发现（`文件:行`） | 处置 |
| --- | --- | --- | --- |
| M-1 | Medium | `auto_resume.py:713-715` 注释仍写「resume 以 `save(base=None)` 整份覆写会话（既有缺陷，台账 A80）」——被本 entry 复核证伪；唯一能改它的 81.6 已 `built`（写集窗口关闭） | **已落改**：按宿主裁定把该文件补进 81.8 `write_set`（仅注释），改为「入口屏蔽 + 克隆不共享两层」并点名续跑内容落点；同款旧陈述另两处在 `docs/frame/agent.md`，同批判定见 M-2 |
| M-2 | Medium | R3 的「若不写须在文档写明续跑内容去哪看」在 81.9 的 description 里缺席；`docs/frame/agent.md:85 / :140-142` 三处旧陈述无人承接 | **已落改 + 升层**：`docs/frame/agent.md` 补进 81.8 `write_set`（新增「续跑内容的落点」段、订正 clone 行与已知缺口 A80 句）；81.9 的 `description` 已补「A80 口径」一段，只保留一致性复核 + 台账改写，epic Notes 记 Decision |
| M-3 | Medium | plan 的量化证据与改动面不符（`+203/-1` vs 实测 `+233/-1`），Code Map 行号漂移（`:170-197` / `:917-948` / `:951-1030`） | **已落改**：按 `git diff --numstat` 重算（源码 `+48/-3`、测试 `+199/-1`、docs `+10/-3`、票树+Notes `+20/-1`），行号逐个复核订正 |
| L-1 | Low | `test_auto_resume_owns_no_session_file` 的 docstring 把「会话目录为空」说成与克隆断言并列的第二道牙（实际该层**不独立成立**，要写盘须同时撤掉入口屏蔽） | **已落改**：docstring 改为「层 1 = 本用例的牙；层 2 = 结构性兜底的取证，不独立成立」 |
| L-2 | Low | `mask_session_id_on_resume` 的 `session_id is None` 早退无判据（注入 `if resume is None:` ⇒ 每条续跑多一条 `Ignoring session_id=None`，现有测试面全绿） | **已落改**：`test_resume_does_not_write_the_session` 加 `caplog` + `assert _ignoring_warnings(caplog) == []`；宿主注入验证 → `1 failed`，复原后 `sha256` 逐字节一致、`3 passed` |
| L-3 | Low | entry `verify` 的形态②后半（「续跑内容能定位」）未落在本 entry 新例 | **已落改**：`assert snapshot.final_answer == "done"`（快照即续跑内容的落点） |
| Info-1 | Info | 屏蔽点在 façade（`loop.py:265/:293`），`execute_run` / `stream_run` 本身仍接受 `session_id + _resume` 组合；当前全仓只有 façade 两处调用（`grep` 核实） | 不处置，记此条；若将来出现模块直调，按「必须经 façade」补守卫 |
| Info-2 | Info | 屏蔽 WARNING 无结构化字段（对比 `run_auto_resume … candidates=`），若后续要用 grep 判据可补 `event=session_id_masked` | 不处置：该行是「本会写掉别人会话」的异常路径，当前无生产调用点，不引入新日志契约 |

**宿主侧独立反证（不采信实现者自述）**：删掉 `loop.py:293`（`run_stream()` 的屏蔽行）⇒
`test_run_stream_masks_session_id_when_resuming` **1 failed / 2 passed**；按原样写回后 `sha256`
`5b7cd519…0b46b` 与注入前逐字节相同、`3 passed`。注入 L-2 那条同样实测 `1 failed` 后逐字节复原。
