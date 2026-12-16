---
title: "E88-S05 · Compose 持久化覆盖双根"
ticket: 5
status: built
baseline_revision: "8d7e486e3d88d86f9a6238c06d147b9389cdd045"
---

# E88-S05 · Compose 持久化覆盖双根

<frozen-after-approval>

## Tasks & Acceptance

1. 修改 `docker-compose.yml`、`deploy/README.md`、`Dockerfile`。只读根文件系统下能写会话、账本、运行记录、记忆和定时任务，重建后可读回。
2. 在 `tests/test_compose_storage.py` 补充回归，验证目标行为与失败分支。外部环境验证按增量 PRD 单列。

## Verification

`python -m pytest -q tests/test_compose_storage.py`

</frozen-after-approval>

## Implementation Notes

`python -m pytest -q tests/test_compose_storage.py`（附 --tb=short，禁用缓存）。仅将 `docker-compose.yml` 临时注入回归（撤回修复或翻转判据），4 failed, 1 passed in 1.75s。恢复实现后 5 passed in 1.21s。

`python -m pytest -q tests/test_compose_storage.py`（附 --tb=short，禁用缓存）。仅将 `docker-compose.yml` 临时注入回归（撤回修复或翻转判据），4 failed, 1 passed in 2.62s。恢复实现后 5 passed in 1.68s。

收口审查：通过。重建模拟已读取实际挂载清单，Docker 实机缺口单列。
