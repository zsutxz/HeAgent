# /loop 契约 · epic 内并行批

> 本文件是 `workflow.md` 拆出的章节，与它同属流程真源；章节归属见 `workflow.md` 的「文件地图」。

## epic 内并行批（parallel batch）

同 epic 内互不冲突的 entry 可以**成批并行**：宿主一次开多个子会话跑实现，批末由宿主**串行**收口门禁、`mark`、提交与交接。
**默认并行**：声明齐全且七条件全过的相邻 entry 一律成批；串行是 fail-closed 兜底，只落声明缺失或条件不过的那几条。

**声明（Step 06 写，义务）。** 每条 entry 默认声明两个键（组批门控的输入，`tickets.py` 不读它们）：

- `parallel_group`：非空组名，同组才可成批；缺省 = 该条串行兜底，须在 plan 写明原因（带门 / 依赖并发中的 entry / 单条已满负荷）；
- `write_set`：该 entry 会改的**全部**仓库相对路径（新建文件、测试文件、fixture 都要列），必须完备。

**七条件**（全过才成批；成员按 `next` 的 `ready_to_start` 表序取相邻条目）。

| 条件 | 判据 |
|---|---|
| 同 epic 同组 | `parallel_group` 相同且非空；跨 epic 不成批（epic 是 `after` 与收口的边界） |
| 写集不相交 | 成员 `write_set` 非空、两两不相交（派生产物见「批级共享写集」） |
| 依赖已交付 | 成员 `after` 全部交付，且不依赖批内其他成员（依赖并发中的 entry 不可证安全） |
| 无门 | 都没有 `hitl` / `plan_checkpoint` / `done_checkpoint`（`auto` 下自动放行也不改这条：checkpoint 的语义是逐条核对） |
| 无未决 | 都没有 `unknown`、未裁决的核心 `Ask First` 与竞争方案 |
| 批大小 | ≤ 3（用户点名最多 5，写集仍须两两不相交） |
| 门禁可串行 | 源码树、容器 workspace 与设备腿只有一份，并行只发生在实现阶段；做不到就退回串行 |

**执行形态。**

1. `task_parallel` 一次开 N 个子会话，每条正文与该条单跑时**逐字相同**（entry 全文、epic 全文、`find` 的 plan 路径、`after`
   所指 plan 的 Code Map / Design Notes / Plan Change Log），另加一句「本批并行、只准写 `write_set` 内的路径」；
2. 返回后逐条核对产物；Step 07 实现子会话按各自 `write_set` 写盘，宿主批末跑一次 `git status --porcelain` 做**写集审计**：
   出现「本批写集 ∪ 宿主自写产物」之外的 tracked 改动 ⇒ 该条判失败并**撤销本 epic 的并行授权**（此后串行到 epic 收口）；
   untracked 只记警告（夹具与新产物本就是未跟踪写入）；
3. 实现全部落盘后宿主**串行**跑门禁：先逐条跑各自 `## Verification`（批内共享的仓库四件套只跑一次），结果按 entry 分行写进
   `progress.md` 与各自 plan；
4. 门禁不过只回退该条：`git checkout -- <该条 write_set 内的 tracked 路径>` 并删掉它新建的文件，其余条照常收口；同一条连续
   两轮仍失败即 `mark <goal 目录> <ref> blocked`，按显性失败处理；
5. 逐条 `mark <status>`（各 plan 是不同文件，互不干扰），再按声明序**逐条提交**：每次 `git add` 只装该条的 `write_set` 与 plan，
   禁 `-A` / `.`。

**批级共享写集。** 派生文档与守卫基线天然被多条 entry 牵连（`framework.md` 的模块规模表、`ChatViewModelSizeTest` 上限、注释与
配色守卫）：它们**不算写集相交**，由宿主在批末按落盘后的实测数字统一重算一次，作为批收尾提交（`docs(<e编号>): 批内派生文档重算`），
实测值记 `progress.md`。

**批是一次 checkpoint 单元。** 带门成员不进批（七条件第 4 条），人工确认按批一次，不按条拆（`auto` 下也自动放行）。
**交接点同样逐条**：并行只并行**实现**，收口仍逐条——每提交一条就按「上下文交接与续跑」覆盖写一次交接块
（`- 本轮结论` 记该条、`- 下一条` 记同批剩余），批末最后一条再把 `- 本轮结论` 换成整批结论；不攒到批末才写。
