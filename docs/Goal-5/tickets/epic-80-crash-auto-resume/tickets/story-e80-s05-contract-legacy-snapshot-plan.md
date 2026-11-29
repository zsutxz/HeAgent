---
ticket: 5
ref: 80.5
code: E80-S05
epic: epic-80-crash-auto-resume
risk: low
hitl: false
covers: ["R5"]
baseline_revision: c42ef3b4322269e8672d1a23550ac1d80fc7fd2f
status: built
---

# E80-S05 · 契约零破坏判据 + 旧快照夹具

## Intent

<frozen-after-approval>

新增 `tests/test_auto_resume_contract.py` 钉住契约：`RunEventKind` 成员集与 `RunStatus` 三档不变、`SCHEMA_VERSION == "2"`、`RunSnapshot` 无新必填字段、`engine/` 无 resume / auto-resume 语义字样；新增旧快照夹具 `tests/fixtures/run_snapshots/snapshot-v2-legacy.json`（字段集为现行 v2、不含新元数据）并被加载走通续跑；既有事件黄金样本零改动。不改 `tests/test_architecture_contracts.py`（并行 lane 互撞点）。

verify：`pytest tests/test_auto_resume_contract.py tests/test_events_jsonl.py tests/network/test_ws_event_contract.py -q` 全绿

</frozen-after-approval>

## Boundaries & Constraints

**Always**

- 只写 2 个文件（都是新建）：`tests/test_auto_resume_contract.py`、
  `tests/fixtures/run_snapshots/snapshot-v2-legacy.json`。
- 本条是**纯判据票**：`src/**` 逐字节不变（注入反证也不靠改源码，见「Verification」附录）。
- 判据钉**值集合**而非成员顺序（`StrEnum` 迭代序不属契约）；宽而稳，行为判据留给
  `test_auto_resume_{judge,scan,visibility}.py`。
- 源码取证优先 AST：注释 / docstring 里自述「不复用 `run_resumed`」是**正确写法**，文本匹配会误判成红。
- 每条守卫都要带**活性证据**（阳性控制或注入反证），否则恒真守卫只是装饰。

**Never**

- 不改 `src/**`（含 `docs/frame/*.md` 里「engine 不认识 resume」的实现面）——本条只补判据。
- 不改 `tests/test_architecture_contracts.py`（并行 lane 的固定互撞点）、`docs/framework.md`、
  `docs/frame/*`。
- 不改既有 `tests/test_auto_resume_{judge,scan,visibility}.py`，也不 import 它们的私有辅助
  （复制进新文件，测试模块之间不成依赖）。
- 不改 `tests/test_events_jsonl.py` / `tests/network/test_ws_event_contract.py`（黄金样本
  **零改动**是 R5 的判据之一，不是待办）。
- 不改 `tests/fixtures/README.md`（写集外；`run_snapshots/` 的数据域登记见「遗留」）。

## Plan

1. 夹具 `tests/fixtures/run_snapshots/snapshot-v2-legacy.json`：`RunSnapshot.model_dump(mode="json")`
   的现行 v2 字段集（7 键）原样落地，形状取「崩溃当时停在 `running`」：`iteration=3`、
   `updated_at` 早于 `started_at` 之后 6 分钟、`metadata` 只有既有的 `progress_summary`
   （**无** `auto_resume` / `resumed_from_iteration`）、`results=[]`、`final_answer` / `error` 均 `null`。
2. `tests/test_auto_resume_contract.py` 顶部：`__file__` 锚定落点常量（`_ENGINE_DIR` / `_AGENT_DIR` /
   `_LEGACY_SNAPSHOT`）+ 四份白名单（`_SSE_EVENT_KINDS` 7 / `_ENGINE_EVENT_KINDS` 28 /
   `_RUN_STATUSES` 3 / `_SNAPSHOT_REQUIRED_FIELDS` 2）+ `_ENGINE_FORBIDDEN_TOKENS`。
3. AST 辅助三个：`_emitted_kinds`（抽 `._emit("<kind>", …)` 的常量首参）、`_imported_modules`
   （抽 `import` / `from … import` 目标）、`_engine_sources`（含 `__init__.py`，且**自证非空**）。
4. R5 事件面 4 例：SSE 值集合、引擎 `KNOWN_KINDS` 值集合、`run_resumed` 仍在且唯一、
   `SCHEMA_VERSION == "2"`。
5. R5 状态面 1 例：`{s.value for s in RunStatus} == {running, completed, failed}` + 无 `CANCELLED` 成员。
6. AD-80-7 2 例：续跑段只发 `run_started`、扫描器零发射（**阳性控制** = 抽取器必须在
   `message_ports.py` 检出 `run_resumed`）；`trigger` 值唯一真源 = `AUTO_RESUME_TRIGGER`
   （并禁止 `run_lifecycle.py` 出现手写字面量 `"trigger": "auto"`）。
7. R5 快照面 1 例：必填集合 == `{context, prompt}`，其余字段逐个校验
   `default is not PydanticUndefined or default_factory is not None`。
8. INV-2 2 例：`engine/` AST 导入面不含 `heagent.agent*`；`engine/` 全文不含
   `auto_resume` / `auto-resume` / `run_resumed`。
9. R5 旧快照 2 例：字段集与 `RunSnapshot.model_fields` 逐键相等 + 校验通过 + 两个 metadata 键缺失 +
   `is_auto_resume()` 为假；复制到临时 `RunStore` 后 `AgentLoop.resume()` 返回 `"done"`、
   `run_started.details` 有 `resume` 无 `trigger`、终态 `COMPLETED`。
10. 收口记录项 1 例（80.4 审查归本条）：假 `close_stale_runs_once` + `_mark_auto_resume` 抛
    `RuntimeError` ⇒ 新 run 答案 `"done"`、`run_started` 照发、`skipped == [resume_failed]`、
    占位保留、旧快照仍 `FAILED` 且标记未落盘。

## Tasks & Acceptance

- [x] T1 夹具 `snapshot-v2-legacy.json`（47 行，现行 v2 字段集、无 80.x 新键）。
- [x] T2 落点常量 + 四份白名单 + 禁止记号表（`test_auto_resume_contract.py:47-108`）。
- [x] T3 AST 三辅助（`:111-152`）：`_emitted_kinds` / `_imported_modules` / `_engine_sources`。
- [x] T4 替身与夹具辅助复制（`:155-203`）：`_config` / `_StubProvider` / `_stale_ctx` / `_seed`。
- [x] T5 事件面 + 状态面 + 线协议 5 例（`:206-241`）。
- [x] T6 AD-80-7 2 例（`:244-269`）。
- [x] T7 快照必填面 1 例（`:272-289`）。
- [x] T8 INV-2 engine 两守卫（`:292-319`）。
- [x] T9 旧快照 2 例（`:322-364`）。
- [x] T10 收口记录项端到端 1 例（`:367-443`）。**合计 13 例，443 行。**

**Acceptance（对应 entry verify + R5 五条）**

- **AC1**（R5「无新 `RunEventKind`」）`{k.value for k in RunEventKind}` == 7 档白名单；
  `set(KNOWN_KINDS)` == 28 条白名单。新增/删除/改名任一发生即红。
- **AC2**（R5「`SCHEMA_VERSION="2"` 不变」）常量逐字 `"2"`。
- **AC3**（R5「`run_resumed` 未挪用」）`run_resumed` 仍在 `KNOWN_KINDS`，且它是**唯一**含
  `resume` 的 kind、没有任何 kind 含 `auto`；两条续跑路径经 AST 抽取后不含 `run_resumed`，
  扫描器零发射，`message_ports.py` 的合法发射点仍被检出（阳性控制）。
- **AC4**（R5「`RunStatus` 仍三档」）值集合 == `{running, completed, failed}`，`CANCELLED` 不存在。
- **AC5**（R5「旧快照可加载并走通续跑」）夹具字段集 == 现行 v2；`model_validate` 通过；
  两个 80.x metadata 键缺失、`is_auto_resume()` 假；真 `AgentLoop.resume()` 返回 `"done"`、
  `run_started.details` 键集 == `{resume, stream}`（无 `trigger`）、终态 `COMPLETED`、
  `final_answer == "done"`。
- **AC6**（R5「`RunSnapshot` 无新必填字段」）必填集合 == `{context, prompt}`；其余字段必须自带默认值。
- **AC7**（INV-2 / INV-5）`engine/` 导入面零 `heagent.agent*`；全文零 `auto_resume` /
  `auto-resume` / `run_resumed`。
- **AC8**（80.4 收口记录项）标记步骤抛错 ⇒ `resume_failed`、新 run 零影响、占位保留。
- **AC9**（entry「既有事件黄金样本零改动」）`tests/test_events_jsonl.py` 与
  `tests/network/test_ws_event_contract.py` 未改且跑通（含在本条 verify 命令里）。

## Verification

| 命令 | 期望 / 实测 |
| --- | --- |
| `.heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_auto_resume_contract.py -q` | **13 passed in 1.92s** |
| `… -m pytest tests/test_auto_resume_contract.py tests/test_events_jsonl.py tests/network/test_ws_event_contract.py -q`（**entry verify**） | **55 passed in 2.67s** |
| `… -m pytest tests/test_auto_resume_judge.py tests/test_auto_resume_scan.py tests/test_auto_resume_visibility.py tests/test_architecture_contracts.py tests/test_run_status_contract.py tests/test_fixtures_contract.py -q` | **100 passed in 14.76s** |
| `… -m pytest tests/test_auto_resume_contract.py tests/test_coverage_store.py tests/test_session_resume.py tests/test_event_lines.py -q` | **40 passed**（13 + 7 + 6 + 14，宿主收口时逐文件复核；原先误记为 86） |
| `… -m ruff check tests/test_auto_resume_contract.py` | `All checks passed!`（首跑 1 处 SIM300 Yoda 已 `--fix`） |
| `… -m ruff format --check tests/test_auto_resume_contract.py` | `1 file already formatted` |
| `MYPYPATH=src … -m mypy tests/test_auto_resume_contract.py` | `Success: no issues found in 1 source file`（不带 `MYPYPATH=src` 会把 `heagent` 解析成 site-packages 的无 stub 安装版，报 11 条 `import-untyped`，属调用方式问题） |
| `… -m mypy src` | 243 files，**只剩 1 条既有错** `tools/sandbox/winjob.py:91 Module has no attribute "WinDLL"`（Linux 上 Windows 平台 stub 不可见，与本条无关；`src/` 未改） |
| `… scripts/contract_snapshot.py --check` | 五份全 `[OK]`（公开面零漂移） |
| `git status --porcelain` | 仅 2 个新路径（`tests/test_auto_resume_contract.py`、`tests/fixtures/run_snapshots/`）⇒ `src/**` 逐字节未动 |

实测行数 / 摘要：`tests/test_auto_resume_contract.py` 443 行（sha256 `d4fafa20e831…`），
`tests/fixtures/run_snapshots/snapshot-v2-legacy.json` 47 行（sha256 `a3616f41ed42…`）。

### 注入反证（实跑；**不触碰 `src/**`**，只变异临时输入）

| # | 注入（配方） | 期望 | 实测 |
| --- | --- | --- | --- |
| A1 | 临时模块写 `import heagent.agent`，喂给 `_imported_modules` | 命中 `heagent.agent` ⇒ T8 红 | `A1 import guard: HIT ['heagent.agent']` |
| A2 | 临时模块写 `loop._emit("run_resumed", …)`，喂给 `_emitted_kinds` | 命中 ⇒ T6 红 | `A2 emit guard: HIT ['run_resumed']` |
| A3 | 临时模块正文写入 `auto_resume` 字样，比对 `_ENGINE_FORBIDDEN_TOKENS` | 命中 ⇒ T8 红 | `A3 token guard: HIT ['auto_resume']` |
| A4 | 往 `KNOWN_KINDS` 造一条 `run_auto_resumed` 后与白名单求差 | 差集非空 ⇒ T4 红 | `A4 kind whitelist: HIT ['run_auto_resumed']` |
| B1 | 原夹具复制进临时 store 后 `AgentLoop.resume()` | details 键集 `{resume, stream}`，无 `trigger` | `B1 clean fixture details: ['resume', 'stream'] trigger_absent= True` |
| B2 | 同一夹具复制后置 `metadata.auto_resume=true` | 出现 `trigger="auto"` ⇒ AC5 的断言会红 | `B2 poisoned fixture details: ['resume','stream','trigger'] trigger= auto assertion_would_be RED` |
| C1 | 去掉 `_mark_auto_resume` 注入（真实现）跑同一场景 | 真续跑 `executed == [stale_id]` ⇒ AC8 的 `executed == []` 是注入所致 | `C1 no injection: executed= ['f083…21f'] skipped= []`，`'executed == []' would be RED` |

配方（复跑用，一次性脚本，跑完即删）：

- A 组：`tempfile` 里写三份合成模块 → 直接调
  `contract._imported_modules` / `contract._emitted_kinds` / 比对 `_ENGINE_FORBIDDEN_TOKENS`；
  A4 = `{"run_auto_resumed"} - contract._ENGINE_EVENT_KINDS`。
- B 组：读夹具 JSON，`metadata[ar.AUTO_RESUME_METADATA_KEY] = True` 后与干净副本各跑一次
  `AgentLoop.resume()`，比较 `run_started.details` 键集。
- C 组：`_seed(store, _stale_ctx(status=FAILED))` + `AutoResumeScanner(_config(), engine,
  clone_loop_for_resume(loop)).submit([stale_id])`，不打补丁看 `report.executed`。
- **为什么不做「真改 `src/` 再复原」的注入**：本条 entry 明确要求「配方写进 plan 即可，不要真改源码」，
  且并行 lane 正在同一工作树上跑；`src/` 逐字节不变是可核验的更强证据。

## Implementation Notes

**实现要点（为什么这么写）**

- **两份事件白名单而不是一份**：`RunEventKind`（`network/http_protocol.py`，7 档 SSE 类型）与
  `events.protocol.KNOWN_KINDS`（28 条引擎事件名）是**两个**契约面，`run_resumed` 只活在后者的
  `KNOWN_KINDS` 里。R5 的两句话（「无新 `RunEventKind`」「`run_resumed` 未挪用」）落点不同，
  合成一份会让「SSE 加一档」和「引擎加一个 kind」两类漂移只有一处能抓。
- **AST 抽取而不是 grep**：`auto_resume.py` 的 docstring 与注释里**必须**出现 `run_resumed`
  （写清「不复用它是刻意的」）；`engine/*.py` 的 docstring 里**必须**出现
  `:class:`~heagent.agent.loop.AgentLoop``（讲清上层怎么用）。文本匹配会把这两类正确写法判红，
  于是事件面走 AST、engine 域字样走「全文查但只查那三个 engine 一处都没有的记号」。
- **阳性控制是判据的一部分**：`message_ports.py` 里 `wait_if_paused` 的
  `_emit("run_resumed", …)` 是合法暂停/恢复发射点，抽取器必须在那儿命中；否则「两条续跑路径
  没有 run_resumed」可能只是抽取器坏了（恒真守卫）。同理 `_engine_sources()` 自证非空。
- **夹具取 `RUNNING` + `progress_summary`**：崩溃快照的真实形状就是停在 `running`（sweep 的输入），
  且 `progress_summary` 是 80.x 之前就有的 metadata 键 ⇒ 续跑会走
  `WindowReset.build_resume_messages` 分支，比空 metadata 更能证明「旧快照按原样可用」。
  夹具里刻意**不**放 `sandbox_workspace` / `sandbox_decision`：那两项只在
  `executor.sandbox_runner` 非 None 时才被读，放进夹具会把本判据绑到宿主沙箱配置上。
- **快照必填面用 `is_required()` + entry 给的逐字段配方并存**：`is_required()` 求集合更易读，
  逐字段那层用 entry 指定的 `default is not PydanticUndefined or default_factory is not None`，
  两处同时成立才放行（前者防新增必填，后者防「必填靠 `default_factory` 假装有默认值」的误读）。
- **AC8 的失败点选 `_mark_auto_resume`**：那是自动续跑链上唯一一处真要落盘的动作
  （`RunStore.save`），也是最可能真炸的一步；注入点比 `resume()` 更靠前，能同时验证「占位保留、
  不重试、旧快照不被污染」三件事。

**Decision（本 entry 就地裁定，需宿主确认）**

- **不做「真改 `src/` 再复原」的注入**（见 Verification 附录末条）。反证强度用
  「探测器活性 + 输入变异 + 无注入对照」三件补足，换来并行 lane 期间 `src/` 零触碰。

**记录项：只记录，不实现**

- **取消路径的标记留存**（80.4 收口审查记录项）：`CancelledError` 不经 `on_run_failed` /
  `finish_run`，`_mark_auto_resume` 写下的 `metadata.auto_resume` 会留到下次 sweep；同进程
  `_ATTEMPTED_RUN_IDS` 挡住重复、跨进程会重新标记。属**既有边界**（进程退出/容器关闭时
  「本次尝试没跑完」本身不可判定），本条**不**加判据、**不**加清理点 ⇒ 归 **80.6** 文档面记录。
- **`_mark_auto_resume` 二次 `load` 不复核 `status`**（同上记录项）：它只写两个 metadata 键，
  不检查「这期间 run 是否已被人手工推进/终态」。与「显式 resume 优先」的 brief R7 有缝；
  加一行守卫会改变 80.4 已 `built` 的行为面，且需要先定「复核到非预期 status 时归哪个 reason」
  ⇒ 本条**不**动，归 **80.6 / 后续**独立裁定。

**遗留（写集外，交宿主）**

- `tests/fixtures/README.md` 的「数据域」表尚未登记 `run_snapshots/`（`test_fixtures_contract.py`
  只要求表里列出的域存在，不要求反向完备 ⇒ 不红）。按该 README 的约定「新增数据配 `README.md`
  说明来源与再生方式」，建议随文档面一并补：
  `snapshot-v2-legacy.json` = 现行 v2 字段集的崩溃快照，手工维护（**不**由脚本再生），
  消费方 = `tests/test_auto_resume_contract.py`。
- plan 状态按派单要求停在 `in-progress`；条目标 `built` 与票树 `mark` 由宿主在验收后执行。

**越界事项：无**

- 未触碰 `src/**`、`tests/test_architecture_contracts.py`、`docs/framework.md`、`docs/frame/*`、
  既有三个 `test_auto_resume_*.py`、`tests/test_events_jsonl.py`、`tests/network/test_ws_event_contract.py`、
  `tests/fixtures/README.md`；`contract_snapshot --check` 五份 `[OK]` ⇒ 公开面零漂移。

## 收口审查（entry 级，2026-11-29）

只读审读子会话按 R1（11 条对账）+ R2（守卫**假阴性**评估）复查，全部探针在临时目录/临时模块上跑，未动 `src/`。**结论 = 有条件通过**：P1 两项当轮落改、P2 四项便宜修正一并落地。

**R1 通过项（实证）**：`RunEventKind` 7 档与 `RunStatus` 三档 / `SCHEMA_VERSION == "2"` / `RunSnapshot` 必填集 == `{context, prompt}` 且每字段有默认或 factory / 夹具顶层 7 键与 `context` 10 键与 `model_fields` 对称差为空 / `metadata` 仅 `progress_summary` / 旧快照走通 `resume()` 且 details 无 `trigger` / 既有事件黄金样本与 `test_architecture_contracts.py` 零改动（`git log` 取证均早于 E80）/ `src/**` 逐字节未动。

**当轮落改**

1. **P1-1 事件面零新增的缺口（M）**：原用例只断言「发了 `run_started`」，往 `run_lifecycle.py` 追加一个 `auto_resume_step` 事件**全绿**（叠加 `KNOWN_KINDS` 是开集、已有 5 个未登记 kind 的先例）。落改：给 `test_auto_resume_paths_emit_only_run_started` 加上界 `assert lifecycle <= _ENGINE_EVENT_KINDS`（`message_ports` 同款）。注入未登记事件 ⇒ `1 failed, 12 passed`；复原 `13 passed`、逐字节相同。
2. **P1-2 plan 数字订正**：Verification 的「86 passed」实测为 40 passed（13+7+6+14），已改。
3. **P2 项**：旧快照那例的 details 收紧成精确键集 `{resume, stream}`；`metadata` 键集与 `Message.model_fields` 各补一条对账；`_ENGINE_EVENT_KINDS` 的 docstring 从「引擎事件全集」订正为「**已登记**事件名（开集，不作过滤），真正的零新增由发射集上界兜住）」；`_engine_sources()` 由 `glob` 改 `rglob`（堵将来 `engine/<sub>/` 静默失明）。

**记录项（不改，去向已定）**

- 导入面 `from heagent import agent` / 相对导入的假阴性**已被** `tests/test_architecture_contracts.py::test_no_reverse_dependency_on_agent` 兜住；`importlib.import_module` / `__import__` 属全仓**既有**双层缺口，不记本 entry 欠账。
- `if TYPE_CHECKING:` 导入本守卫判红、架构契约判绿（口径冲突，本守卫刻意偏严）：engine 当前零此类引用，记入本 plan 即可。
- `engine/` 记号面只禁 `auto_resume` / `auto-resume` / `run_resumed`，不禁裸 `resume`（engine 有 31 处合法 workflow `resume`）——范围外扩会误红，符合 R5 意图。
- `results: []` 使 `ToolResult` 反向兼容无样本；`tests/fixtures/README.md` 未登记 `run_snapshots/`（`test_fixtures_contract.py` 3 passed，属单向校验）⇒ 两项归 **80.6 文档面**。
