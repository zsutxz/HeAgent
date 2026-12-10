---
title: "E84-S07 · 真容器判据：改名免疫 + 缺失项不可自建（宿主跑）"
ticket: 7
status: dropped
---

# E84-S07（dropped）

## 为什么 drop

本票的验收核心是「`mv .git .git.bak` 失败 / 改名后宿主不执行容器写的 hook」，即 **rename 免疫**。实现期证据表明
该性质在现有挂载模型下**不可达**：bind mount 只能逐路径覆盖，`.git` 目录本身若不是 mountpoint，容器就能把它改名后
重建；而把 `.git` 整体改成 mountpoint（整目录 ro）会让 git 在 `.git/` 根创建的瞬态锁文件（`index.lock` /
`config.lock` / `HEAD.lock`）写不进去 ⇒ 容器内 `git add` / `git commit` 必失败（与「只读面不打 dead git」冲突）。
bind mount 模型没有 overlay 语义，除非引入 overlayfs / FUSE（新机制 = 新立项 + 新依赖），故本票无可交付的正面判据。

## 去处

- 机制上限与证据 → 台账 **A89**（`frozen`，裁定指针 = 2026-12-10 E84 收口三审 + 本票的实现期否决；恢复条件 =
  引入 overlayfs / FUSE 或等价可写上层后重切「`mv .git` 失败」探针）。
- 目录型缺失项的「容器不可自建」已由 **E84-S06**（tmpfs 占位）交付；文件型缺失项并入 A89 的裁定。
- 真容器侧「只读面生效 + git 仍可用」的证据仍由 84.4 的用例承担（宿主跑，台账 A91）。

## 若恢复

需要先有新机制决策（AD），再重切三件事：① 可写上层形态（overlayfs / FUSE / 逐路径 rw 放行）；② 「瞬态锁文件
可写」的判据（`git add` 在干净仓库上跑通）；③ rename 探针（`mv .git .git.bak` 期望 `EBUSY`）。三者缺一不可，
否则会重演「判据宣称 rename 免疫而实现拿不出证据」。
