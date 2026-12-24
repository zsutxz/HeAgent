---
review_loop_iteration: 2
---

# E94 服务端终态恢复评审

## 范围

298a2128..c050951f 全部 E94-S01 改动。依据 R15、R17、R18、AC07、AC11 和冻结计划，使用 bmad-code-review、守卫反证和 code_review。命令见下表。

## 镜头一 · 规格对账

1. 高，run_history.py:261，旧快照缺根字段时写回会固化进程目录，导致原项目查不到。三个镜头共同命中。
2. 中，run_history.py:180，回放与失败原因回退没有排除异 ID 事件。

## 镜头二 · 不变量与守卫反脆弱

3. 中，run_history.py:274，无效旧证据会阻止真实时限写入，R3 同时命中。
4. 中，run_history.py:277，布尔秒数可被转换为有效浮点值。
5. 中，test_terminal_recovery.py:190，原文件未改不足以证明未另写异 ID 文件。

## 镜头三 · 三镜头对抗

6. 高，store.py:471，陈旧收尾把已确认取消和超时转成失败。
7. 高，service.py:468，持久化等待无上限，名额无法归还。
8. 中，run_history.py:269，缺执行锁竞争证据。
9. 中，test_terminal_recovery.py:119，实例重建未覆盖新进程与维护。

十项核查还覆盖旧根、无效标记、取消、三类时限、可信终态和普通关停。后四项主路径有可观察断言，未重复计为缺陷。同一根因去重，未凑足十条独立缺陷。

## 落改清单

| 编号 | 已落改位置 | 验证 |
|---|---|---|
| 1 | run_history.py 旧记录回写前补原根 | old_snapshot_round_trip 跨目录回读 |
| 2 | run_history.py 事件转换前排除显式异 ID | foreign_rollout 同查详情和事件。初次扩大检查 1055 绿 1 红，原多根夹具把两条记录写成 run-1。Step 07 同步校正 test_http_run_history_replay.py:89 的两条输入，保留全部断言 |
| 3 | record_run_timeout 复用历史状态判据 | inherited_timeout 替换无效标记并保留首次有效证据 |
| 4 | _valid_timeout 严格验证浮点时限 | 布尔输入不写盘 |
| 5 | test_foreign_snapshot 增加其他 ID 文件断言 | 归属检查反证两项均红 |
| 6 | store.py 增加 closed_as_stale，历史详情区分维护与业务失败 | 四个子进程分别推进七小时，原取消及三种时限保留 |
| 7 | service.py 将写盘等待限制为关停预算的一半 | stuck_timeout_save 终态唯一，活动名额归零 |
| 8 | old_snapshot_round_trip 加执行锁争用 | 争用不覆盖，释放后正常 |
| 9 | test_maintenance_preserves_terminal 新进程回读 | 进程内执行真实清理，另以新服务实例验证 HTTP GET |

| 宿主命令或反证 | 结果 |
|---|---|
| 新增维护、旧记录、继承、异 ID、阻塞组 | 修复前 7 红 1 绿，显式切换工作目录后纳入回归 |
| 副本删除写侧归属校验，pytest -k foreign_snapshot | 2 红，原版 2 绿 |
| python -m pytest -q tests/network/test_terminal_recovery.py tests/network/test_run_detail_endpoint.py | 59 通过 |
| python -m pytest -q tests/network tests/test_architecture_contracts.py tests/test_http_console_project_run.py tests/test_ws_project_adapter.py tests/*store*.py tests/*stale*.py | 1056 通过，1 条 Starlette 弃用警告 |
| python -m ruff check 与 format，python -m mypy src，python -m bandit -q -ll -r src | 通过 |

## 结论

按首次归类计 R1 两项、R2 三项、R3 四项。合计高 3 中 6，均在 E94 修复或补证。三镜头复核通过，未闭合 0。缺少首份快照或写盘失败时不能保证恢复，保持无证据不推断。独立进程验证存储维护，HTTP 采用应用实例重建。

## 追加范围评审发现（2026-12-23，未放行）

范围为 `9bc1f53b` 的 94.2、94.3 与 `0656bcb4` 的 AC12、AC13。上文结论只适用于 94.1。三名子会话均报告执行了只读委派禁止的命令，其附加测试数字不计入门禁。以下为中途记录，待核项不计作已证实缺陷。

### 镜头一 · 规格对账

R1 中，`tests/test_chat_input.py:39,60,103` 缺少采纳后继续编辑、错误提示逐项核对、成功后跨轮失败、取消、清空与额外调用计数的完整证据。转 05b 规划编辑和跨轮回归。

### 镜头二 · 不变量与守卫反脆弱

R2 待核，`interactive.py:499–530` 非 TTY 父任务取消与 TTY 行为可能不同，意外异常时后续监听任务可能未回收。先对照变更前行为及 `tests/test_cli_run_prompt.py` 再判归属。宿主守卫反证未跑。

### 镜头三 · 三镜头对抗

宿主用 `SlashRegistry` 注册 help，历史为 `/hex`，向 `edit` 输入按键，末尾回车。首次辅助导入误用 chat_input，未运行编辑，改从 slash 导入后复现以下结果。

| 编号 | 位置 | 行为及证据 | 等级与去向 |
| --- | --- | --- | --- |
| 1 | chat_input.py:188,204 | 上键取历史，退格再 Tab 得 `/he`，应可补全 `/help` | 中，05b 追加编辑修复 |
| 2 | chat_input.py:199 | `ab` 左移后 Tab 再输 X 得 `abX`，无候选仍跳到末尾 | 中，同 1 |
| 3 | chat_input.py:143 | a、Esc、b 得 a，丢失 b | 高，同 1，修复前阻止放行 |
| 4 | chat_input.py:152 | 括号粘贴 `👩‍💻` 返回 `👩💻`，丢失 U+200D | 高，同 1 |
| 5 | chat_input.py:211 | `/help` 后上键仍为 `/help`，唯一精确匹配占用方向键 | 低，同 1 核对历史行为 |
| 6 | slash.py:156 | 模糊匹配可跨层直达，符合现有 `/stvw` 用例 | 排除，不限缩非连续匹配 |
| 7–8 | chat_input.py:94 | 1 MiB、队列容量与单帧边界缺联合断言 | 中，05b 追加 WS 验证 |
| 9–10 | test_cli_ws_e2e.py:326 | 收帧数取自生产缓冲区，仅一轮，缺独立帧数与连续轮次断言 | 中，同 7 |

### 落改清单与结论

以上待处理项尚未分票，续跑先核清工作区，再由宿主补反证，回 05b 分票。提交前五文件 pytest 74 通过，仅作基线。当时未闭合，后续处置见末节。

2026-12-24 追加项 R1、R2 及 R3 第 1–5、7–10 项统一转 94.4，已解决，见末节。对照 9bc1f53b 父版本，非 TTY 父取消已由外层捕获，既有契约只要求回收，保留语义。

## 增量核验 298a2128..0978bedd

并行审读返回旧源码片段及未经允许的命令结果，未采信子会话计数。宿主核对原工作区状态和独立树差异，95 项通过。R1 编辑、建议、错误提示，R2 异常回收，R3 原 1–5、7–10 由 0978bedd 落改。图片验证按签名与载荷大小核对传输，不承诺解码或临时文件大小。

- R3 高，store.py:479 写回缺归属的旧取消快照后详情从 cancelled 变为 None。宿主复现，追加 E94-S05，已解决，见末节。
- R2 中，chat_input.py:250 未捕获 Python 3.11 目录循环链接 RuntimeError。宿主复现，追加 E94-S06，已解决，见末节。

## 增量收口 298a2128..61cfb546

六条票按 E94 范围复核。撤销并行授权后串行审读，宿主复验命令见 Step 07 汇总。

| 镜头 | 核验与去向 | 结论 |
| --- | --- | --- |
| R1 规格 | 0978bedd 补齐编辑、单次提交、跨轮清除和错误提示。test_chat_input.py、test_cli_run_prompt.py:128 覆盖正常与异常退出。 | 通过 |
| R2 不变量 | interactive.py:518 在 finally 回收监听。61cfb546 在 chat_input.py:62 转换目录异常，保留光标。 | 通过 |
| R3 对抗、边界与验证缺口 | 原 1–5 由 94.4 修复，6 保留非连续匹配，7–10 由 test_cli_ws_e2e.py:319–353 逐轮核对 1、86 个文本帧及原始字节。d5192137 在 store.py:481 保留旧快照缺字段语义，异根 404，重复查询无写入。 | 通过 |

隔离副本中强制完整写回、取消对 RuntimeError 的捕获。`python -m pytest -q tests/network/test_terminal_recovery.py tests/test_chat_input.py -k 'legacy_cancel_owner or clipboard_symlink_loop'` 在副本 3 失败 1 通过，切回原实现 4 通过。两项追加缺陷均已修复，未闭合 0。
