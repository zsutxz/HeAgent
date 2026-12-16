---
title: "E88-S10 · 文件锁取消安全"
ticket: 10
baseline_revision: "9eacd895748297b80c9815c63d894b42637acb56"
status: built
---

<frozen-after-approval>

## Tasks & Acceptance

打开、获取、释放取消时等待线程结束再关闭描述符，保留取消和互斥。

## Verification

`python -m pytest -q tests/test_file_locking.py`

</frozen-after-approval>

## Code Map

["src/heagent/pub/persist.py", "tests/test_file_locking.py"]

## Implementation Notes

R1（high）修复。`file_lock` 通过 `run_in_executor` 保留各阶段的 Future，每次取消后用新的 `shield` 等待同一次操作完成。打开期间取消由等待方关闭迟到的 fd，获取和释放期间取消由原清理路径关闭 fd。重复取消保留首次 `CancelledError`，同时发生的线程异常作为异常原因保留。取消可能等到获取锁超时。

新增 6 个事件同步用例，覆盖打开、获取、释放三个阶段的成功和异常分支。两次取消之间让出事件循环，检查线程完成前任务仍在等待、fd 未关闭、持锁期间互斥有效，完成后检查关闭次数、取消传播和重新获取。

`python -m pytest -q tests/test_file_locking.py` 通过，21 passed in 2.72s。两个 Python 文件均通过 Ruff 检查和格式校验。

88.10 宿主串行复跑 `python -m pytest -q tests/test_file_locking.py`，21 passed。反证 取消打开时不关闭描述符 得到 1 failed，复原后通过。

独立审查 R1、R2 通过。文件锁取消后等待线程再关闭描述符。
