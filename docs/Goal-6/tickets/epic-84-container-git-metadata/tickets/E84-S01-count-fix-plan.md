---
ticket: 1
ref: 84.1
code: E84-S01
epic: epic-84-container-git-metadata
risk: low
hitl: false
covers: ["R4"]
baseline_revision: 55283e2d99adc68346d7269ac8150f0b25862724
status: built
---

# E84-S01 · 方案文档计数订正（8 → 7 条，规模按实表）

## Tasks & Acceptance

映射 epic 的 **R4**（← 信封 R8；Step 01 的 G-7 复核）：方案文档 `todo/solutions/T-20261130-5_外部参考借鉴清单.md` 的正文存在三处
「八条 / 8 条采纳项」，而实列采纳项只有 P1–P7 共 7 条；「规模」行的「S×3 / M×4 / L×1」与实表不符（实表 S = P1/P3/P6 三条、
M = P2/P4 两条、P7 标 M–L、L = P5 一条）。本 entry 只订正这两类字面，并在「变更记录」补一行来源。

**接受判据**：正文不再出现「八条」「M×4」「S×3」；「7 条」与实表规模串出现且自洽；采纳项判据、不采纳表 11 条、验收判据、
待用户裁决四段逐字未改（`git diff` 只显示三处字面 + 一行变更记录）。

**不做**：不改 P5 相关表述（留 E87-S01 落地后一并回写）；不动任何判据命令；不改附录（dsh 归档段属冻结历史）。

## Verification

```bash
grep -n "八条\|M×4\|S×3" todo/solutions/T-20261130-5_外部参考借鉴清单.md   # 期望 0 命中
grep -n "7 条采纳项" todo/solutions/T-20261130-5_外部参考借鉴清单.md      # 期望 ≥1 命中
git diff --stat                                                        # 期望只显示该文件
pytest tests/test_docs_links.py -q                                     # 期望 5 passed
```

## Implementation Notes

**实测结果（宿主 2026-12-10，HEAD 55283e2d 之上）**

- `grep -c "八条" / "S×3" / "M×4" / "8 条采纳项"` ⇒ 全部 **0**；`grep -c "7 条采纳项"` ⇒ **2**（规模行 + 变更记录）。
- `git diff --stat` ⇒ `1 file changed, 4 insertions(+), 3 deletions(-)`，只该文件；三个 hunk = 规模行 / 「八条采纳项」句 / 变更记录既有行，另加一行订正记录；`## 验收判据` / 不采纳表 11 条 / `## 待用户裁决` 零 hunk。
- `pytest tests/test_docs_links.py -q` ⇒ `5 passed`。

**entry 级收口审查（只读子会话）结论：有条件的通过** → 条件已闭环：本 plan 原有「结果见下 Implementation Notes」的悬空引用，本节即补齐。

- R1 规格对账：四条判据全部实测达标；diff 边界严格（只三处字面 + 一行记录）；四段禁改面零偏移。
- R2 守卫有牙：**不适用成立**——纯文档 entry、无代码/契约面可断言，且把计数钉成字面断言会随后续票合法变动而假红（E87-S01 还要回写 P5 表述），属反守卫。

**遗留**：P5 相关表述留 E87-S01 落地后一并回写（本 entry 刻意不动）。
