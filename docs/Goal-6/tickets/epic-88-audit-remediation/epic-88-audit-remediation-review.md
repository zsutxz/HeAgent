---
review_loop_iteration: 5
status: in-progress
---
# E88 收口审查

## 范围

2026-12-23 经用户授权，在 `9e69c6f6` 完成第五轮复审。范围为 S01–S17，沿用 S01–S16 已有三审，核查 `84aecb3e..9e69c6f6` 的 F05 修复及与重放和背压的衔接。

2026-12-22 复审 `34bd8a99` 覆盖 S01–S16，S01–S13 沿用历史证据。R1 规格、R2 不变量与 R3 code_review 并行复核。`python -m pytest -q tests/network tests/test_http_agent_api.py` 在 e834f141 对应实现 835 通过，34bd8a99 对应实现 843 通过。Ruff 检查、格式和 mypy 均通过。

2026-12-22 在 `4a116166` 复核 S01–S14。S01–S13 沿用下列三审，增量审查 db240d86 与 4a116166，依据 R12 / R32。

前轮覆盖 E88-S01～S13，重点审查增量提交 `a0df5c55` 及其后对 S13 的 P1 修复。判据来自 E88 Requirements、R31、各票 Verification 与客户端审计报告。实跑命令包括 `python -m pytest -q tests/test_shell_project_workspace.py tests/test_sandbox.py tests/test_sandbox_docker.py tests/test_ws_project_adapter.py tests/test_winjob_backend.py`，结果 246 passed、8 skipped，`ruff check src tests scripts examples`、`ruff format --check src tests scripts examples`、`mypy src`、`python scripts/static_contract_check.py` 均通过。Linux 环境未提供 Docker、Firejail、ADB，Windows 专项按平台跳过。

## 镜头一 · 规格对账

S17 符合 R12 / R32。`endpoints_run.py:38–59` 覆盖发送响应头失败、取消和正常结束。`test_http_run_service.py:595–653` 在限额 1 下持有旧队列强引用，确认快照释放，立即重订阅可收齐文本和终态。

S16 重放顺序符合要求。首次消费前断开未释放登记资源，R1 与 R3 共同命中 F05。

R1：`service.py:161` 依赖最后一条事件，迟到文本影响详情，与 R3 共同命中。Low：范围和验收清单漏 R32，回 05b 同步。

- S01–S12 保留原收口证据，票树均已完成，原四项外部证据仍由 A92 台账管理。
- S13 已实现运行项目优先级、Shell 子进程 `cwd`、无效项目显式失败、会话目录优先、Firejail/Docker/WinJob 选择路径和降级回归。
- `src/heagent/tools/sandbox/process.py:281-299` 统一选择会话目录或运行项目，并校验目录有效性。
- `src/heagent/tools/sandbox/session.py:209-233` 对 Docker 可用性和 WinJob 平台选择包装方式，降级使用宿主 Shell 语义。
- 并发项目、文件/Git/Shell 交叉读写、服务进程 cwd 不变、会话清理不删除项目均有回归。

结论为本地规格对账通过。真实 Windows/WinJob、Docker/Firejail 和 Android 新旧会话仍缺证据，不能把这些场景写成已通过。

## 镜头二 · 不变量与守卫反脆弱

R2：`http_protocol.py:296,317` 可选错误码与 `docs/architecture/network.md:97–105` 一致。WS 首个错误前的 partial 已守住，S15 已验证唯一终态及正常关闭。

| 注入或边界 | 结果 | 去向 |
|---|---|---|
| b7b33470 源码运行 S15 的 full_window 或 only_the_end_marker 用例 | 5 红，复原 5 绿 | F01、F02 已修复 |
| 53dbd338 源码运行 replay_is_fixed_at_registration 用例 | 8 红，复原 8 绿 | F03、F04 已修复 |
| 84aecb3e 源码运行 disconnect_before_first_sse，注入响应头失败和取消 | 2 项因残留失败，9e69c6f6 两项通过 | F05 已修复 |
| 把 Shell cwd 恢复为服务进程 cwd | 并发、失效项目和降级用例失败 | 已落改，反证保留 |
| 禁止执行期间 `os.chdir()` | 测试通过 | 已落改 |
| 删除或替换运行项目 | `NotADirectoryError` 或启动失败，无误写 | 已落改 |
| 删除或替换会话目录 | `NotADirectoryError`，不回退到项目 | 已落改 |
| 有效会话叠加失效项目 | 会话目录优先执行 | 已落改 |
| Docker 不可用的持久会话 | 使用宿主会话 cwd，写入会话目录 | 已落改 |
| Linux WinJob 降级持久会话 | 使用 POSIX Shell 包装 | 已落改 |

会话、项目和后端默认目录的优先顺序已固定为会话目录、运行项目、后端构造配置。`os.chdir()` 未被实现调用。未发现凭据、日志或路径围栏回归。

## 镜头三 · 三镜头对抗

增量 R3：High F01，`records.py:195–210` 关闭时挤掉最早事件。宿主复现实验中 SSE 和 WS 容量 1 仅剩结束信号，容量 2 丢失文本。Medium F02，`records.py:106` 允许终态后发布，末事件由 error 变为 text，详情读取值为 None。

1. 原生后端真实挂载未在本机运行，只有参数和 Mock 证据，标记为外部证据缺口。
2. Windows `cmd` 与 WinJob 原生行为未在 Windows 执行，标记为外部证据缺口。
3. Android 客户端项目切换、错误历史纠正和服务重启后的逐轮关联未实测，标记为外部证据缺口。
4. 子代理工作区传递链已静态追踪并有既有回归，但没有真实子代理跨项目 Shell 的直接端到端证据，标记为外部证据缺口。
5. 目录失效、并发、降级、会话清理及服务 cwd 不变均有直接测试，已落改。
6. 旧会话的错误历史没有被删除，纠正路径仍需要 Android 侧观察，标记为外部证据缺口。
7. Docker 探测和会话包装曾出现回退 cwd 错误，已补 `is_available()` 和宿主包装测试，246 项回归通过。
8. WinJob 在 POSIX 的错误包装曾出现，已限制为 Windows 平台条件并补回归。
9. 会话目录有效性曾缺守卫，已在唯一选择函数补齐并验证。
10. 全局 cwd 短暂切换曾无法由前后值断言发现，已加入运行期间 `os.chdir` 反证。

上述 S13 发现中，代码级高优先级项均已落改并重跑。剩余事项属于真实平台或客户端联调证据缺口，不能在本地伪造关闭。

复审 e834f141：R2、R3 共同命中 F03 High。`service.py:537` 和 `ws_server.py:85` 在首次发送才取快照，窗口 1 登记前已有 seq 1，登记后失败只收到 2。F04 Medium，登记后产生的 seq 1 由快照发送后仍占队列，随后终态触发误摘除。宿主已复现 SSE 两种顺序。

复审 `34bd8a99` 新增 F05 Medium。`records.py:88–91,160–170`、`service.py:535–546` 和 `endpoints_run.py:102–116`。宿主在已失败的记录上设置窗口和订阅限额各为 1，登记后对未开始迭代的 SSE 生成器调用 `aclose()`，释放局部引用并回收。订阅集合仍有 1 条，快照仍有 1 条，再次登记返回 False。生成器内部 finally 尚未启动。该实验验证服务层，未模拟真实网络断连。

## 落改清单

- F03、F04 已由 34bd8a99 修复。`records.py:160–170` 登记快照，`service.py:536`、`ws_server.py:84–89` 在首次消费取出。宿主复核容量 1 的两种时序都得到序号 1、2。
- F05 已由 88.17（`9e69c6f6`）解决。`records.py:156–159` 仅按当前队列移除订阅和快照，`service.py:545–546` 与响应外层共用该操作。`test_ws_server.py:689` 的游标注释已订正。验证覆盖 Starlette 进程内 ASGI 响应。绕过响应层自行登记时，关闭未启动的生成器不会触发其内部清理，登记方仍须显式释放。

- F01、F02 已由 e834f141 解决。records.py:87–89、185–188、220–241 预留结束位置、隔离迟到发布。835 通过，旧代码 5 红、复原 5 绿，WS 核验关闭码与唯一终态。低优先级清单缺项在 05b 补齐，既有 R32 不变。

- `process.py` 的 Shell cwd 与统一工作区选择，已落改并通过 246 项回归。
- Docker、Firejail、WinJob 的运行项目选择，已落改并通过参数及降级回归。
- 持久会话的 Docker/WinJob 降级包装，已落改并通过组合回归。
- 会话目录有效性守卫，已落改并通过删除和普通文件注入。
- 外部平台及 Android 验收，出 Goal 的真实联调与证据缺口，记录在 integration report，不冒充通过。

## 结论

第五轮复核通过，R1、R2、R3 各新增阻塞项 0，F01–F05 已闭合。三镜头各保留 S13 外部验收缺口 1 项，指向同一组实机证据。未进入 Step 08。命令和结果见 [门禁重跑](../../step-07-epic-closeout/epic-closeout.md)。
