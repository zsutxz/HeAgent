# ADR-002 · 测试数据唯一宿 `tests/fixtures/`

> **状态**：accepted（Epic 63 retro 提案，2026-11-18 用户批准）
> **来源**：plan `tickets/epic-63-测试体系增强/tickets/story-63.7-test-data-mgmt-plan.md`；commit `b75075a`
> **治理面**：`tests/` 树内所有静态测试数据

**Context.** 测试数据此前散落在 `tests/js/`、`tests/contract_baselines/`、`tests/network/` 等多处，引用方式靠各文件自行拼路径，迁移一次就有断链风险（63.7 一次搬迁涉及 4 份契约基线 JSON 与 2 个 node 探针）。

**Decision.** `tests/fixtures/` 是 `tests/` 树内唯一的静态测试数据存放点，分域目录（`ws_tls/`、`contract_baselines/`、`js/`）+ 域名级 `README.md` 说明来源与再生方式；引用一律经 `Path(__file__)` 锚定或 conftest 的 `fixtures_dir` fixture，禁止裸 CWD 相对字符串。守卫是 `tests/test_fixtures_contract.py` 的可执行判据（Epic 63 立项时三条，E80-S08 起四条，条数与增量见文末 Amendment）：stray 非 `.py` 文件即红并点名、`README.md` 的「数据域」表格行必须逐域登记全部数据域、`fixtures_dir` 必须解析到真实根且 `ws_tls` 材料在位。

**Why.** 约定写在文档里会腐化，写成判据才有强制力——新增数据一旦放错位置，测试立刻点名而不是等某次迁移后发现断链。`__file__` 锚定保证从任意 CWD 启动 pytest 都成立（裸相对路径在多项目控制台/容器场景会断）。

---

**Amendment（E80-S08，2026-11-29）**

- **判据增至四条**：新增「`fixtures/` 下磁盘真实子目录集合与 `_DATA_DOMAINS` 白名单**双向相等**」——少一个域 = 新域无人看守，多一个域 = 白名单留了假声明，任一方向不成立即红。同一轮把 `README.md` 的登记判据收紧为**只认「数据域」表格行**里的 `` `域/` `` 形态：散文里提一句不再算登记，裸子串匹配也会因 `tls` 被 `ws_tls` 命中而假通过。
- **数据域由三域扩到五域**：新增 `tls/` 与 `run_snapshots/`。上面 Decision 段写的三域是该决策**立项时**的叙述，保留原样不改写；数据域的现状以本条与 `_DATA_DOMAINS` 白名单为准。
- **为什么补**：`tls/` 长期躺在 `README.md` 的数据域表之外，而旧判据仍全绿——只校验「白名单里声明的域在 README 里有登记」的单向子串判据，对磁盘上新增的域根本不设防。补上以磁盘为真源的双向判据、再把域补全，守卫才对新增数据域真正有牙。
