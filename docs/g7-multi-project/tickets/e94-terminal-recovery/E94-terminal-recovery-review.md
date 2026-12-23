---
review_loop_iteration: 1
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
