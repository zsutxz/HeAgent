# E87 集成报告 · P5 取舍（不做 `per_run` 共享容器）

- 被测面：E87 唯一 entry（87.1）+ 三审 3 条落改
- 被测 HEAD：`af23f5d5`

## 集成场景

| # | 场景 | 命令 | 结果 |
| --- | --- | --- | --- |
| E87-I1 | 反向断言三条（argv 逐字节 / 无复用形态 / 档位仍四档 / `src` 无 `per_run` 字面）随 E84 的 argv 判据同批跑 | `pytest tests/test_sandbox_docker.py -q -k "argv or per_run or tiers"` | **8 passed, 63 deselected** |
| E87-I2 | 文档门与链接：§3.3 新增、§3.2 与 §7 两处过时结论订正 | `python -m mkdocs build --strict` / `pytest tests/test_docs_links.py -q` | rc 0 / 0 warning；**5 passed** |
| E87-I3 | 台账同根因扩写不新开号（A91） | `pytest tests/test_deferred_ledger.py tests/test_deferred_id_registry.py -q` | 含在 Step 08 的 155 passed 里 |
| E87-I4 | `docs/sandbox.md` §3.3 的两条实测（容器内） | 见 §3.3 表：`/tmp` 文件不跨命令、`pip install --no-index --target` 装的依赖命令 B 不可见、镜像内门禁可跑（全量 6481 passed 等） | 实测记录已落文档 |

## 发现

- **Critical 0 / High 0 / Medium 0 / Low 0**（本步无新发现；三审的 3 Medium 已在 `af23f5d5` 之前的落改里修掉）。
- 证据缺口：宿主三项成本（`docker build` 时间 / 层数 / 冷启动中位）需宿主 docker，已在 §3.3 给可粘命令并扩写 A91。
- epic `-review.md` 未闭合 0；三审记录计数一致。
