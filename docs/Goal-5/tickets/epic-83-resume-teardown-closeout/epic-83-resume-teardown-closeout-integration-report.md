---
type: integration-report
epic: epic-83-resume-teardown-closeout
code: E83
date: 2026-12-01
---

# E83 · 系统集成报告（收尾链记账补齐与判据重整）

## 集成场景（逐条：命令 + 观察结果）

### I1 记账面交叉引用双向往返

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_goal5_bookkeeping_contract.py -q
7 passed in 1.09s
$ grep -rn "2026-12-01 记录 · 83.1" docs/ | wc -l
5
```

观察：四份已放行产物各含同一锚点、`progress.md` 记录头在、锚点不悬空；记录段带四个短 sha 与
`settle_after_close`；`run_lifecycle.settle_after_close` 可导入且入口层调用点恰一处。

### I2 收尾链判据面（E81 交付的代码 + 本轮记账）

```
$ … -m pytest tests/test_auto_resume_single_entry.py tests/test_cli_http_lifecycle.py tests/test_auto_resume_drain.py -q
50 passed in 6.98s
$ grep -c "def test_" tests/test_auto_resume_single_entry.py
14
```

观察：四条失败路径（close 抛 Exception / 裸中断 / announce 抛错 / settle 被打断）与「主因归属不动」各有用例；
`settle` 追新批次、`close()` 早退按旗标补收各有判据。

### I3 文档与台账守卫

```
$ … -m pytest tests/test_docs_links.py tests/test_goal5_bookkeeping_contract.py -q
12 passed in 4.93s
$ … mkdocs build --strict 2>&1 | grep -c WARNING
0
```

### I4 生产代码零改动复核

```
$ git -c safe.directory=/workspace diff 781cfdeb..HEAD -- src/ | wc -l
0
```

观察：E83 两个提交（`33d6da50` / `e1bd0ff8`）与 `E83-S03` 的提交只改 `docs/Goal-5/` 与新增判据文件；
E83 的 Boundaries「生产代码零改动」成立。

## 本 epic 的集成缺陷与修复

| # | 级别 | 现象 | 处置 |
| --- | --- | --- | --- |
| X1 | Medium（已修） | `src/heagent/agent/run_lifecycle.py:242` 与 `src/heagent/cli/interactive.py:323` 在 HEAD 上 `ruff format --check` 不过（两个 `fix(e81)` 提交留下的长行） | 本步做 **format-only** 修复（不改语义）；`ruff format --check src tests scripts` ⇒ **562 files already formatted**；收尾链三文件 50 passed 复跑绿 |

## 结论

E83 四个集成场景全部通过；记账面从「人肉 grep」升级为可复跑判据（7 例 + 两条注入反证）；
生产代码零改动；`mkdocs --strict` 0 WARNING；一条既有格式门禁红已在本步修复。
