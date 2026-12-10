---
type: epic
code: E85
parent: brief
slug: epic-85-run-facts-and-verify-world
covers: ["R2", "R4", "R10", "R11"]
sources: ["todo/solutions/T-20261130-5_外部参考借鉴清单.md", "docs/Goal-6/step-03-analyze-requirements/report.md", "src/heagent/engine/store.py", "scripts/verify_baseline.py"]
after: ["epic-84-container-git-metadata"]
risk: medium
refined: false
---

# E85 · P6 run 快照 commits/dirty_files + P7 verify_world.py 四子命令与残留台账三档

## Description

run 快照能回答「这次 run 改了什么、提交了什么」（commits 取 base_head..HEAD，dirty_files 计工作树未提交改动，非 git 或采集失败写确定性空值且只 WARNING 不阻断收尾，旧快照缺键仍可反序列化）；同时新增 scripts/verify_world.py 的 create/doctor/ledger/cleanup 四子命令，world 落 <data_root>/tmp/verify/<run_id>/（不在容器挂载面内），ledger 复用既有 VERDICT 词汇并给 CLEAN / LEAK / UNVERIFIABLE 三档退出码 0/1/2，无 key 时 UNVERIFIABLE + exit 2 绝不 exit 0。P7 只交骨架，不跑真 provider。

## Outcome

run 事实可核：事后一条命令说清一次 run 的文件事实，ledger 成为 P2 的落点，无 key 时不假装成功。

## Done when（已知）

- [ ] 新快照带两字段、旧快照（无该键）仍可读且按空处理
- [ ] verify_world.py 四子命令可调，ledger 能列出 commit / dirty 事实
- [ ] 无 key 场景输出 UNVERIFIABLE 且 exit 2；人为留容器 ⇒ exit 1 且点名

## Boundaries

- 不跑真 provider（无 key 时不 exit 0）
- 不复制 doctor 的诊断职责，只做 run 级事实审计
- 不动 scripts/verify_baseline.py 的 VERDICT 判读

## Requirements

（本 epic 仍为 `refined: false`；Requirements 由 Step 06 细化时写定，引用父级 R 编号。）
