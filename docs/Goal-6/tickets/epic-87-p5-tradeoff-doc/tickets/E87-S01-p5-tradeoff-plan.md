---
title: "E87-S01 · P5 取舍文档 + 反向断言"
ticket: 1
status: built
baseline_revision: "2af7afe2"
---

# E87-S01 · P5 取舍文档 + 反向断言

## Intent

**问题**：P5（「同一 run 内多条命令共享一台可写容器」）是一个**看起来能省冷启动**的想法，讨论过多次但没有任何
落纸的结论；不写下来，下一个会话就会重新论证一遍，或者有人顺手在 `build_run_argv` 里加个 `--reuse` 试试。

**做法**：把取舍写成一条**可核对的决定**——① 本环境能测的两条实测（一次性容器口径、镜像内已装依赖时门禁可跑）；
② 宿主才测得的三项（build 时间 / 层数 / 冷启动）**显式标注未实测**并给出可直接粘的命令（指向台账 A91）；
③ 书面理由五条 + 再评估条件三项（**同时**满足才重开）；④ 加两条反向断言把「共享容器形态」钉在判据外面
（argv 逐字节 + `src` 无档位字面）。

## Boundaries & Constraints

**Always**

- 本 entry **零代码改动**：只改 `docs/sandbox.md` 与 `tests/test_sandbox_docker.py`（`write_set` 就这两条）。
- 实测数据必须标注环境（镜像 / OS / Python 版本）与「容器内可测 / 宿主才可测」的分界；**不得**把估算值写成实测值。
- 再评估条件要可判（数字阈值 + 数据来源），不写「以后再看」。
- 反向断言要能拦住三种典型落法：给 `docker run` 加复用参数、改成 `docker exec`、提前 `docker create` 再复用。

**Never**

- 不改 `build_run_argv` 的输出、不改 `docs/sandbox.md` 的「每条命令一台一次性容器」口径。
- 不新增配置键 / 档位参数 / 容器模式。
- 不把「未实测」写成「已实测」，也不因为测不到就把结论标成「待定」——结论是**不做**，缺的只是成本数字。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
| --- | --- | --- | --- |
| 固定输入 argv | workspace 无 `.git` | 与基线整表逐字节相等（22 项） | 断言失败即「argv 形态变了」 |
| 出现复用参数 | argv 含 `--reuse` / `--volumes-from` / `exec` / `create` / `start` | 判据红 | — |
| `src` 出现 `per_run` / `shared_container` 字面 | 新增档位名 | `test_no_per_run_container_mode_in_source` 红并点名 `文件:行` | — |
| 宿主未测三项 | 无 docker daemon | 文档显式写「未实测」+ 可粘命令 + 指 A91 | 不伪造数字 |
| 容器内文档门 | `mkdocs build --strict` | 实测 exit 0（订正原文「只能宿主跑」的过时结论） | — |

## Code Map

- `docs/sandbox.md`
  - 新增 **§3.3 P5 取舍**：结论 / 实测两项 / 未实测三项（宿主命令）/ 五条理由 / 再评估条件三项 / 判据指针。
  - §3.2 末尾订正一处过时结论：`mkdocs build --strict` 自 lock 含 `mkdocstrings` 起**容器内可跑**
    （2026-12-11 实测 exit 0），原文的「只能宿主跑」划掉并注明日期与依据。
- `tests/test_sandbox_docker.py`
  - 判据 28：`test_run_argv_is_byte_exact_and_reuses_no_container`（整表对位 + 五类复用痕迹排除 + `--rm` 正面证据）。
  - 判据 29：`test_no_per_run_container_mode_in_source`（`src/heagent` 全量扫字面，报 `文件:行`）。

## Tasks & Acceptance

| 任务 | 验收 |
| --- | --- |
| 一次性容器口径实测 | 命令 A 写 `/tmp` 文件成功、命令 B `No such file or directory`（文档记命令与结果） |
| 镜像内门禁可跑实测 | `pip list` 七件 + 全量 `6479 passed` / `ruff` / `mypy` / `mkdocs` / `bandit`（文档列当日实测输出） |
| 宿主三项标注未实测 | 四条可粘命令 + 「回填即闭合」+ 指 A91 |
| argv 逐字节 | 判据 28（22 项整表） |
| 零档位字面 | 判据 29 + `grep -rn "per_run" src/heagent` = 0 |

## Verification

基线（改前 `2af7afe2`）：`pytest tests/test_sandbox_docker.py -q` = 68 passed。

改后：

- `python -m pytest tests/test_sandbox_docker.py -q` = **70 passed**（+2 条反向断言）
- `python -m pytest tests/test_sandbox_gates_image.py tests/test_docs_links.py -q` = 绿（运维门与文档链接）
- `python -m ruff check src tests` / `python -m ruff format --check tests/test_sandbox_docker.py` = 通过
- `python -m mkdocs build --strict` = exit 0 / 0 warning
- `grep -rn "per_run" src/heagent` = **0 命中**；`grep -n "再评估条件" docs/sandbox.md` = 1 命中
- 全量 `python -m pytest -m "not integration and not benchmark" -q` = 6481 passed（本 entry +2 例）

## Triage Log

| 注入 | 判据 | 结果 |
| --- | --- | --- |
| A 给 `docker run` 加 `--reuse` | 判据 28（整表 + 复用痕迹） | RED `2 failed, 68 passed` |
| B 把 `--pull=never` 挪走（argv 顺序变化） | 判据 28 整表对位 | RED `2 failed, 68 passed` |
| C 往 `src` 塞 `per_run` 字面 | 判据 29 | RED `1 failed, 69 passed` |
| 还原 | — | `70 passed` |

**已知边界**：宿主三项（build 时间 / 层数 / 冷启动）**未实测**——本环境无 docker CLI 与 socket（`§7` 早已成文），
已把命令与回填口径写进 §3.3 并指向台账 A91（同一根因：宿主凭证缺失）。结论（不做 `per_run`）不依赖这三个数字，
它们只用来校准「再评估条件」的阈值。
