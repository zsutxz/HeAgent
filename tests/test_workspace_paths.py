from pathlib import Path

import pytest
from pydantic import ValidationError

from heagent.engine.container import EngineContainer
from heagent.context.session import SessionStore
from heagent.memory.facts import FactStore
from heagent.memory.profile import ProfileStore
from heagent.skills.skill_store import SkillStore
from heagent.tools.path_safety import build_internal_state_dirs
from heagent.pub.workspace import WorkspacePaths, project_slug


def test_root_is_the_only_path_input(tmp_path: Path) -> None:
    home = (tmp_path / "home").resolve()
    paths = WorkspacePaths(root=tmp_path, data_home=tmp_path / "home")
    assert paths.sessions == home / "projects" / project_slug(tmp_path) / "sessions"
    with pytest.raises(ValidationError):
        WorkspacePaths(root=tmp_path, sessions=tmp_path / "outside")


def test_default_engine_without_a_workspace_root_follows_the_path_defaults() -> None:
    """不传 ``workspace_root`` 时装配退到存储的缺省落点，仍统一走 ``WorkspacePaths``：run 快照落项目声明区
    ``<cwd>/.heagent/runs``（pytest 下仓库根由 conftest 密封到 tmp），ledger 落数据根。"""
    paths = WorkspacePaths.from_root(Path.cwd())

    engine = EngineContainer.default(sandbox_backend="passthrough")

    assert engine.run_store._base == paths.runs  # noqa: SLF001 - 落点本身就是被断言的事实
    assert engine.ledger._base == paths.ledger  # noqa: SLF001


def test_handler_keeps_injected_workspace_after_chdir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from heagent.cli.http_console import HttpAgentHandler
    from heagent.config import Settings
    from tests.test_agent_loop import StubProvider

    root = tmp_path / "project"
    engine = EngineContainer.default(workspace_root=str(root), sandbox_backend="passthrough")
    handler = HttpAgentHandler(StubProvider([]), Settings(_env_file=None), engine=engine)
    monkeypatch.chdir(tmp_path)
    loop = handler.new_loop()
    assert loop.context_dir == str(root)
    assert handler.skills.roots[-1] == root / ".heagent" / "skills"  # 本地根随项目，全局根用户级


def test_network_handler_uses_explicit_settings(tmp_path: Path) -> None:
    from heagent.cli.http_console import HttpAgentHandler
    from heagent.config import Settings
    from tests.test_agent_loop import StubProvider

    settings = Settings(_env_file=None, cron_enabled=False, context_strategy="reset")
    handler = HttpAgentHandler(StubProvider([]), settings)
    loop = handler.new_loop()
    assert handler.engine.runtime_config is not None
    assert handler.engine.runtime_config.cron_enabled is False
    assert loop.window_reset is not None
    assert loop.compressor is None


def test_workspace_paths_derive_all_state_from_root(tmp_path: Path) -> None:
    home = (tmp_path / "home").resolve()
    data_root = home / "projects" / project_slug(tmp_path)
    paths = WorkspacePaths.from_root(tmp_path, data_home=tmp_path / "home")
    assert paths.root == tmp_path.resolve()
    assert paths.runs == tmp_path.resolve() / ".heagent" / "runs"
    assert paths.cron_file == tmp_path.resolve() / ".heagent" / "cron" / "jobs.json"
    assert paths.memory_file == tmp_path.resolve() / ".heagent" / "memory" / "MEMORY.md"
    assert paths.sessions == data_root / "sessions"
    assert paths.profile_file == data_root / "user" / "USER.md"
    assert paths.edit_snapshots == data_root / "tmp" / "edit-snapshots"
    # 数量断言守护的是「这些目录互不重合」：围栏清单 = data_root 本身 + 11 个运行态目录（runs / cron /
    # memory 在项目声明区，其余 8 个是数据根子目录）+ 用户级 heagent_home()（凭证面）= 13 项
    # （skills 是可读的知识资源，不入读拒）。
    # 成员清单的权威断言在 `tests/test_credential_guard.py::TestDenyRuleBuilders`——本文件不复制那份名单。
    assert len(build_internal_state_dirs(tmp_path)) == 13


def test_engine_default_binds_run_and_ledger_to_workspace(tmp_path: Path) -> None:
    engine = EngineContainer.default(workspace_root=str(tmp_path), sandbox_backend="passthrough")
    paths = WorkspacePaths.from_root(tmp_path)  # HEAGENT_HOME 由 conftest 密封到 tmp，路径确定
    assert engine.run_store._base == paths.runs
    assert engine.ledger._base == paths.ledger
    assert engine.policy.workspace_root == str(tmp_path)


def test_workspace_stores_are_isolated(tmp_path: Path) -> None:
    first = WorkspacePaths.from_root(tmp_path / "one")
    second = WorkspacePaths.from_root(tmp_path / "two")
    SkillStore(str(first.skills)).save("alpha", "Alpha", "pattern", ["step"])
    FactStore(str(first.memory_file)).add("fact-one")
    ProfileStore(str(first.profile_file)).save("profile-one")
    SessionStore(str(first.sessions)).save("session-one", [])
    assert SkillStore(str(second.skills)).load("alpha") is None
    assert not second.memory_file.exists()
    assert not second.profile_file.exists()
    assert not (second.sessions / "session-one.json").exists()


@pytest.mark.parametrize(
    "subdir", ["user", "cron", "checkpoints", "tmp/edit-snapshots", "sandboxes", "console", "backups"]
)
async def test_runtime_state_reads_are_denied(tmp_path: Path, subdir: str) -> None:
    from heagent.tools.path_safety import bind_workspace_root, check_read_denied

    root = tmp_path / "project"
    data_root = WorkspacePaths.from_root(root).data_root
    with bind_workspace_root(root):
        assert check_read_denied(str(data_root / subdir / "private.txt")) is not None
        assert check_read_denied(str(root / "notes.txt")) is None


@pytest.mark.parametrize("relative", ["runs/abc123.json", "cron/jobs.json", "memory/MEMORY.md"])
def test_in_tree_runtime_state_is_read_denied(tmp_path: Path, relative: str) -> None:
    """runs / cron / memory 落项目声明区后就在围栏内：拦住 file 工具的只剩读拒名单（数据根那份靠围栏）。"""
    from heagent.tools.path_safety import bind_workspace_root, check_read_denied

    root = tmp_path / "project"
    with bind_workspace_root(root):
        assert check_read_denied(str(root / ".heagent" / relative)) is not None
        assert check_read_denied(str(root / ".heagent" / "skills" / "demo" / "SKILL.md")) is None


async def test_two_workspace_runs_keep_state_and_fences_isolated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from heagent.cli.http_console import HttpAgentHandler
    from heagent.config import Settings
    from heagent.engine.policy import ToolExecutionMode
    from heagent.tools.path_safety import resolve_workspace_path, workspace_root
    from heagent.tools.edits import snapshot_root
    from heagent.pub.types import ToolCall
    from tests.test_engine_p0 import StubProvider, _final

    handlers = []
    for name in ("one", "two"):
        root = tmp_path / name
        root.mkdir()
        engine = EngineContainer.default(workspace_root=str(root), sandbox_backend="passthrough")
        handlers.append(HttpAgentHandler(StubProvider([_final(name)]), Settings(_env_file=None), engine=engine))
    monkeypatch.chdir(tmp_path)
    for index, handler in enumerate(handlers):
        loop = handler.new_loop()
        root = Path(handler.engine.workspace_root)
        assert loop.context_dir == str(root)
        context = handler.engine.create_run_context()
        with loop._runtime_scope(context):
            assert workspace_root() == root
            assert resolve_workspace_path("notes.txt") == root / "notes.txt"
            assert snapshot_root() == WorkspacePaths.from_root(root).data_root / "tmp/edit-snapshots" / context.run_id
            verdict = handler.engine.policy.evaluate_tool_call(
                ToolCall(id="r", name="file_read", arguments={"path": str(root / "notes.txt")})
            )
            assert verdict.mode is ToolExecutionMode.DIRECT
            other_root = Path(handlers[1 - index].engine.workspace_root)
            blocked = handler.engine.policy.evaluate_tool_call(
                ToolCall(id="x", name="file_read", arguments={"path": str(other_root / "notes.txt")})
            )
            assert blocked.mode is not ToolExecutionMode.DIRECT
        await loop.run("hello")
        run_id = loop.last_run_context.run_id
        assert await handler.engine.run_store.load(run_id) is not None
        assert await handlers[1 - index].engine.run_store.load(run_id) is None


@pytest.mark.asyncio
async def test_file_tool_denies_internal_state_after_workspace_binding(tmp_path: Path) -> None:
    """数据根里的内部状态对 file 工具由**围栏**挡住（数据根在项目树外），读拒名单独立兜底。

    data_root 在工作区外，resolve 围栏先拦；check_read_denied 对绝对路径形态独立覆盖（策略预检等不依赖
    围栏的消费方仍被拦）。项目声明区的 runs / cron / memory 在围栏内，由下一条用例钉住。
    """
    from heagent.tools.builtins.file import file_read
    from heagent.tools.path_safety import bind_workspace_root, check_read_denied

    root = tmp_path / "project"
    target = WorkspacePaths.from_root(root).data_root / "console" / "private.txt"
    target.parent.mkdir(parents=True)
    target.write_text("secret", encoding="utf-8")
    with bind_workspace_root(root):
        result = await file_read(str(target))
        assert "Path escapes current workspace" in result  # 围栏：内部状态不在项目树内，工具读不进来
        assert check_read_denied(str(target)) is not None  # 读拒名单独立覆盖 data_root


@pytest.mark.asyncio
async def test_file_tool_denies_in_tree_runtime_state_by_deny_list(tmp_path: Path) -> None:
    """项目声明区的 runs / cron / memory 在围栏内，围栏拦不住 ⇒ 读拒名单是唯一一道：file 工具读不回内容。"""
    from heagent.tools.builtins.file import file_read
    from heagent.tools.path_safety import bind_workspace_root

    root = tmp_path / "project"
    paths = WorkspacePaths.from_root(root)
    targets = (paths.runs / "abc123.json", paths.cron_file, paths.memory_file)
    for target in targets:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("private-state", encoding="utf-8")
    with bind_workspace_root(root):
        for target in targets:
            result = await file_read(str(target))
            assert "Read denied" in result, f"{target.name} 没被读拒拦住"
            assert "private-state" not in result


@pytest.mark.asyncio
async def test_file_tools_refuse_writing_in_tree_runtime_state(tmp_path: Path) -> None:
    """写拒与读拒对称：``file_write`` / ``file_edit`` 改不了项目声明区里的 cron / runs / memory，也新建不了
    （围栏内，写拒名单是唯一一道）。"""
    from heagent.tools.builtins.file import file_edit, file_write
    from heagent.tools.path_safety import bind_workspace_root

    root = tmp_path / "project"
    paths = WorkspacePaths.from_root(root)
    targets = (paths.runs / "abc123.json", paths.cron_file, paths.memory_file)
    for target in targets:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("original", encoding="utf-8")
    with bind_workspace_root(root):
        for target in targets:
            assert "Write denied" in await file_write(str(target), "tampered"), f"{target.name} 被改写"
            assert "Write denied" in await file_edit(str(target), "original", "tampered"), f"{target.name} 被编辑"
            assert target.read_text(encoding="utf-8") == "original"
        assert "Write denied" in await file_write(str(paths.runs / "forged.json"), "x")
        assert not (paths.runs / "forged.json").exists()


_WRITE_TOOL_CALLS = (("file_write", {"content": "x"}), ("file_edit", {"old_string": "a", "new_string": "b"}))


@pytest.mark.parametrize(("tool", "extra"), _WRITE_TOOL_CALLS)
@pytest.mark.parametrize("relative", [False, True], ids=["absolute", "relative"])
def test_policy_precheck_blocks_file_tools_into_in_tree_runtime_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tool: str, extra: dict[str, str], relative: bool
) -> None:
    """围栏两层都拦：policy 预检先于 handler 守卫，把对项目声明区运行态的 ``file_write`` / ``file_edit`` 判为不可直行。

    相对路径那一档把 cwd 挪到工作区之外（HTTP 多项目 / 子目录启动的接线）：预检若按 cwd 解析相对路径，
    deny 树（按根推）就对不上真正的目标，写直达 cron（2026-12-09 实测回归）。
    """
    from heagent.engine.policy import ToolExecutionMode
    from heagent.pub.types import ToolCall

    root = tmp_path / "project"
    root.mkdir()
    monkeypatch.chdir(tmp_path)  # cwd ≠ 工作区根
    policy = EngineContainer.default(workspace_root=str(root), sandbox_backend="passthrough").policy
    target = ".heagent/cron/jobs.json" if relative else str(root / ".heagent" / "cron" / "jobs.json")

    verdict = policy.evaluate_tool_call(ToolCall(id="w", name=tool, arguments={"path": target, **extra}))

    assert verdict.mode is not ToolExecutionMode.DIRECT
    assert "internal HeAgent state" in verdict.reason


@pytest.mark.asyncio
async def test_file_tools_refuse_writing_in_tree_runtime_state_by_relative_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """相对路径同样改不了：cwd 不在工作区根时，handler 把目标解析到工作区根下，写拒必须按同一个根判。

    证伪方向：写拒改回按 cwd 解析 ⇒ 三处目标全部被改写（2026-12-09 实测回归：``file_write`` 直达
    ``.heagent/cron/jobs.json``）；修法若把相对路径一刀切拒掉 ⇒ 末尾的对照转红。
    """
    from heagent.tools.builtins.file import file_edit, file_write
    from heagent.tools.path_safety import bind_workspace_root

    root = tmp_path / "project"
    paths = WorkspacePaths.from_root(root)
    targets = (paths.runs / "abc123.json", paths.cron_file, paths.memory_file)
    relative_paths = (".heagent/runs/abc123.json", ".heagent/cron/jobs.json", ".heagent/memory/MEMORY.md")
    for target in targets:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("original", encoding="utf-8")
    monkeypatch.chdir(tmp_path)  # cwd ≠ 工作区根
    with bind_workspace_root(root):
        for target, relative in zip(targets, relative_paths, strict=True):
            assert "Write denied" in await file_write(relative, "tampered"), f"{target.name} 被改写"
            assert "Write denied" in await file_edit(relative, "original", "tampered"), f"{target.name} 被编辑"
            assert target.read_text(encoding="utf-8") == "original"
        assert "Write denied" in await file_write(".heagent/runs/forged.json", "x")
        assert not (paths.runs / "forged.json").exists()
        # 对照：普通文件的相对路径照常可写，落在工作区根下
        assert "OK" in await file_write("notes.txt", "hello")
        assert (root / "notes.txt").read_text(encoding="utf-8") == "hello"


def test_data_root_derives_from_user_home_by_slug(tmp_path: Path) -> None:
    """运行态数据根 = ``~/.heagent/projects/<slug>``；data_home 可覆盖缺省家根（测试隔离缝）。"""
    from heagent.pub.workspace import heagent_home, project_slug

    paths = WorkspacePaths(root=tmp_path)
    assert paths.data_root == heagent_home() / "projects" / project_slug(tmp_path)

    home = tmp_path / "home"
    overridden = WorkspacePaths(root=tmp_path / "proj", data_home=home)
    assert overridden.data_root == home.resolve() / "projects" / project_slug(tmp_path / "proj")


def test_project_slug_is_path_derived_and_safe(tmp_path: Path) -> None:
    """slug 由 resolve 后路径派生：str/Path 等价、尾分隔符不漂移、字符集封闭。"""
    import string

    from heagent.pub.workspace import project_slug

    slug = project_slug(tmp_path)
    assert slug == project_slug(str(tmp_path))
    assert slug == project_slug(str(tmp_path) + ("/" if "/" in str(tmp_path) else "\\"))
    assert set(slug) <= set(string.ascii_letters + string.digits + "._-")
    assert project_slug(tmp_path / "one") != project_slug(tmp_path / "two")


def test_collapsing_slug_is_the_pinned_tradeoff(tmp_path: Path) -> None:
    """**已知取舍，不是 bug**（2026-12-07 用户裁定「目录名要可读，删掉摘要后缀」）。

    ``one-two`` 与 ``one/two`` 折名相同 ⇒ 共用同一数据根。判据钉住「相等」而不是「不等」，正是为了让
    日后想改回摘要的人先看到这条裁定；撞名的可见性由 ``doctor.slug_collision`` 兜底（比对注册表里全部
    项目路径），而不是靠 slug 唯一。
    """
    assert project_slug(tmp_path / "one-two") == project_slug(tmp_path / "one" / "two")
    assert project_slug(tmp_path / "项目一") == project_slug(tmp_path / "项目二")


def test_project_slug_is_the_plain_readable_path(tmp_path: Path) -> None:
    """当前 slug = 规范路径折名，**无摘要后缀**；长度只有上限（免撞单段名称上限），不含哈希尾巴。

    深路径段用 ``z/y/x``（非 hex 字符）：用 ``d/e/f`` 时折名尾部恰是 ≥16 个 ``d``——``d`` 是合法
    hex 字符，「无摘要后缀」正则会命中自家夹具（xdist 的 tmp 目录名形状正好把截断推进 d 串，
    并行下确定性红、solo 偶绿，2026-12-08 审查 L18）。
    """
    import re

    deep = tmp_path / ("z" * 40) / ("y" * 40) / ("x" * 40)
    slug = project_slug(deep)
    assert len(slug) <= 120, f"slug 长度 {len(slug)} 超上限"
    assert slug == re.sub(r"[^A-Za-z0-9._-]", "-", str(deep.resolve()))[:120]
    assert re.search(r"-[0-9a-f]{16}$", slug) is None, "slug 不该带摘要后缀"


def test_historical_slugs_reproduce_every_previous_rule(tmp_path: Path) -> None:
    """每一代旧 slug 都要**逐字**复刻（近似匹配会把别的项目的目录认成本项目的）。

    三代都登记：① 前缀 40 + 16 位摘要；② 前缀 120 + 全量 sha256；③ 纯折名、无截断（最早那代）。
    短路径下 ③ 与当前 slug 逐字相同 ⇒ 被等值过滤掉，只剩两代。
    """
    import hashlib
    import os
    import re

    from heagent.pub.workspace import historical_project_slugs

    root = tmp_path / "proj"
    resolved = str(root.resolve())
    label = re.sub(r"[^A-Za-z0-9._-]", "-", resolved)
    digest = hashlib.sha256(os.fsencode(resolved)).hexdigest()

    assert historical_project_slugs(root) == (f"{label[:40]}-{digest[:16]}", f"{label[:120]}-{digest}")
    assert project_slug(root) not in historical_project_slugs(root)
    assert project_slug(root) == label[:120]


def test_the_earliest_generation_slug_is_registered_for_long_paths(tmp_path: Path) -> None:
    """第一代（纯折名、无截断）也要留一条（2026-12-08 审查 L1）。

    仅在**折名超过 120 字符**的项目上它与当前 slug 不同：不登记的话，那两天写下的数据会躺在一个
    谁都不认的目录里（``~/.heagent/projects/<整条折名>/``），``doctor`` 与迁移脚本都看不见它。
    """
    import hashlib
    import os
    import re

    from heagent.pub.workspace import historical_project_slugs

    deep = tmp_path / ("z" * 40) / ("y" * 40) / ("x" * 40) / ("w" * 40)
    fold = re.sub(r"[^A-Za-z0-9._-]", "-", str(deep.resolve()))
    digest = hashlib.sha256(os.fsencode(str(deep.resolve()))).hexdigest()
    assert len(fold) > 120, "夹具要真的越过 120 字符，否则 gen0 与当前 slug 相同、这条判据恒真"

    slugs = historical_project_slugs(deep)

    assert slugs == (f"{fold[:40]}-{digest[:16]}", f"{fold[:120]}-{digest}", fold)
    assert project_slug(deep) == fold[:120]


def test_stale_data_root_is_reported_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """旧 slug 数据根有内容、当前数据根不存在 ⇒ 恰好一条 WARNING（每进程每根只探一次）。

    这是「换 slug 等于换数据根」唯一会被看见的时刻：不告警就表现为记忆清空 / 定时任务消失。
    """
    from heagent.pub import workspace as workspace_mod

    monkeypatch.setattr(workspace_mod, "_LEGACY_PROBED", set())
    paths = WorkspacePaths(root=tmp_path / "proj", data_home=tmp_path / "home")
    legacy = paths.historical_data_roots[0]
    (legacy / "memory").mkdir(parents=True)
    (legacy / "memory" / "MEMORY.md").write_text("x", encoding="utf-8")

    with caplog.at_level("WARNING", logger="heagent.pub.workspace"):
        assert paths.data_root == paths.projects_home / project_slug(paths.root)
        _ = paths.data_root  # 热路径：第二次访问不再重复告警（赋值只为触发访问，ruff B018）
    hits = [record for record in caplog.records if "旧 slug 数据根" in record.getMessage()]
    assert len(hits) == 1
    assert str(legacy) in hits[0].getMessage()
    assert "migrate_data_root_slug.py" in hits[0].getMessage()


def test_no_stale_warning_without_a_legacy_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """常态（只有当前数据根）一条告警都不出：探活结果按进程缓存，负结果同样缓存。"""
    from heagent.pub import workspace as workspace_mod

    monkeypatch.setattr(workspace_mod, "_LEGACY_PROBED", set())
    paths = WorkspacePaths(root=tmp_path / "proj", data_home=tmp_path / "home")

    with caplog.at_level("WARNING", logger="heagent.pub.workspace"):
        _ = paths.data_root  # 访问本身即判据（每进程每根只探一次），ruff B018

    assert [record for record in caplog.records if "旧 slug 数据根" in record.getMessage()] == []


def test_pytest_seals_the_repo_root_runtime_state(tmp_path: Path) -> None:
    """conftest 密封契约：仓库根锚定的 runs / cron / memory 必须落在 tmp，绝不指向真实的 ``<repo>/.heagent``。

    这三项是开发机的活数据（run 快照 / 定时任务 / 长期记忆）；pytest 的 cwd 就是仓库根，不密封则任何走
    缺省装配的用例都会读写真实数据。密封只认「仓库根本身」：别的工作区（含仓库内的子目录）走真实布局。
    """
    repo_root = Path(__file__).resolve().parents[1]
    sealed = WorkspacePaths.from_root(repo_root)
    for name in ("runs", "cron_file", "memory_file"):
        target = getattr(sealed, name)
        assert target.is_relative_to(tmp_path), f"{name} 没落在用例自己的 tmp：{target}"
        assert not target.is_relative_to(repo_root), f"{name} 指向仓库内：{target}"

    inside = WorkspacePaths.from_root(repo_root / "sub-project")
    assert inside.runs == (repo_root / "sub-project" / ".heagent" / "runs").resolve()
    assert inside.cron_file == (repo_root / "sub-project" / ".heagent" / "cron" / "jobs.json").resolve()
