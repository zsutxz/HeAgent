---
title: "E88-S08 · 镜像版本可追溯"
ticket: 8
status: built
baseline_revision: "edf626c4711dd36f9256671bbd5cdc9ed26eb566"
---

# E88-S08 · 镜像版本可追溯

<frozen-after-approval>

## Tasks & Acceptance

1. 修改 `Dockerfile`。指定 VERSION 构建后，检查 OCI 版本标签与输入一致。
2. 在 `tests/test_image_version.py` 补充回归，验证目标行为与失败分支。外部环境验证按增量 PRD 单列。

## Verification

`python -m pytest -q tests/test_image_version.py`

</frozen-after-approval>

## Implementation Notes

`python -m pytest -q tests/test_image_version.py`（附 --tb=short，禁用缓存）。仅将 `Dockerfile` 临时注入回归（撤回修复或翻转判据），1 failed, 3 passed in 2.10s。恢复实现后 4 passed in 1.24s。

收口审查：通过。runner 版本作用域已核对，真实镜像 inspect 仍待验证。
