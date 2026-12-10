"""run 事实（E85 R1 / R2）：``RunSnapshot`` 的 commits / dirty_files / base_head 与采集器。

上半部分（R1，85.1）只用 ``RunSnapshot`` 本身、不起 engine / store、不跑真 git：
1. 旧七字段 JSON（无新键）仍能 ``model_validate``，三字段取默认（``commits == []`` /
   ``dirty_files is None`` / ``base_head is None``）；
2. 三字段写进快照后能序列化回写、再读一致（``model_dump`` → ``model_validate`` 真往返），
   且 ``dirty_files=0``（真的干净）不会塌成 ``None``（未采集）；
3. 判据**有牙**：三字段确实进了 ``model_fields`` 且形状不合法时显性 ``ValidationError``——
   否则「旧快照能读」这条对「压根没加字段、键被 extra=ignore 吞掉」的实现也恒真。

下半部分（R2，85.2）钉 ``engine/vcs_state.collect_vcs_state`` 的采集与失败姿态：
4. 真仓库（``tmp_path`` 现造）能取到 ``base_head..HEAD`` 的提交行（``"<sha>\\t<subject>"``，时间序）
   与 ``dirty_files``；未给基线时 ``commits`` 为空、``base_head`` 退化为采集时的 HEAD；
5. **非 git 工作区 0 次 spawn**且不打 WARNING（记录型替身直接断言调用次数）；
6. 超时 / 宿主无 git / 非零退出 ⇒ 空值 + 具名 WARNING ``vcs_state event=collect_failed reason=…``，
   不抛、不阻断（``dirty_files`` 保持 ``None`` 而不是 ``0``）；``timeout_seconds <= 0`` 显性 ``ValueError``。
"""

from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from heagent.agent.loop import AgentLoop
from heagent.engine import EngineContainer, RunStatus, vcs_state as vcs_state_module
from heagent.engine.context import RunContext
from heagent.engine.store import RunSnapshot, RunStore
from heagent.engine.vcs_state import VcsState, collect_vcs_state, current_head
from heagent.pub.types import Message, ProviderResponse, Role, TokenUsage

#: 85.1 之前的「原七字段」= 旧快照 JSON 的键集（本 entry 新增的三字段不在其中）。
_LEGACY_FIELD_SET = {"context", "prompt", "system", "messages", "results", "final_answer", "error"}
#: 「run 事实 + 输出契约」新增字段；顺序与 store.py 的声明一致。
#: 前三项是 E85-R1 的三字段，`structured_output` 是 E86-R2（P2 输出契约）补的第四个——
#: 这里一并列出，`_legacy_payload()` 才会把它剥掉、旧快照口径仍成立。
_FACT_FIELDS = ("commits", "dirty_files", "base_head", "structured_output")
_PROMPT = "跑一遍门禁并报告结果"


def _legacy_payload() -> dict[str, Any]:
    """造一份**只含原七字段**的快照 JSON（= 80.x 时代 ``RunStore.save`` 的落盘形状）。

    先按现行模型真造一份、再剥掉新键：这样「旧七字段」的口径由 ``RunSnapshot`` 自己派生，
    不会在测试里手抄一份和模型漂开的字面量。剥完立刻断言键集，防 85.2 / 85.3 再加字段时
    这例悄悄退化成「现行快照」而失去判据意义。
    """
    context = RunContext(run_id="6f1b2c3d4e5a4b6c8d9e0f1a2b3c4d5e", status=RunStatus.RUNNING, iteration=3)
    snapshot = RunSnapshot(
        context=context,
        prompt=_PROMPT,
        system="You are HeAgent.",
        messages=[Message(role=Role.USER, content=_PROMPT)],
    )
    payload = snapshot.model_dump(mode="json")
    for name in _FACT_FIELDS:
        payload.pop(name, None)
    assert set(payload) == _LEGACY_FIELD_SET, "旧快照形状漂了：这例必须只含原七字段"
    return payload


def test_legacy_seven_field_json_validates_with_new_field_defaults() -> None:
    """① 旧七字段 JSON 能 ``model_validate``，三字段各取默认值。"""
    payload = _legacy_payload()

    snapshot = RunSnapshot.model_validate(payload)

    assert snapshot.commits == []
    assert snapshot.dirty_files is None
    assert snapshot.base_head is None
    # 既有字段照旧读出：证明走的是正常反序列化（不是把整份 payload 当垃圾丢掉）。
    assert snapshot.prompt == _PROMPT
    assert snapshot.context.run_id == "6f1b2c3d4e5a4b6c8d9e0f1a2b3c4d5e"
    assert snapshot.messages[0].content == _PROMPT


@pytest.mark.parametrize(
    ("commits", "dirty_files", "base_head"),
    [
        # 有提交、有脏文件的 run。
        (["abc1234\tfeat(engine): 快照加 run 事实三字段", "def5678\ttest(engine): 补旧快照兼容用例"], 2, "0" * 40),
        # 干净 run：0 是「采集到了，确实没有改动」，不能塌成 None（未采集）。
        ([], 0, "f" * 40),
    ],
)
def test_fact_fields_survive_a_serialize_then_load_roundtrip(
    commits: list[str], dirty_files: int, base_head: str
) -> None:
    """② 三字段写进快照 → ``model_dump`` → ``model_validate`` 再读，值逐个一致。"""
    context = RunContext(run_id="a" * 32, status=RunStatus.COMPLETED, iteration=7)
    snapshot = RunSnapshot(
        context=context, prompt=_PROMPT, commits=commits, dirty_files=dirty_files, base_head=base_head
    )

    payload = snapshot.model_dump(mode="json")

    assert payload["commits"] == commits
    assert payload["dirty_files"] == dirty_files
    assert payload["base_head"] == base_head
    assert RunSnapshot.model_validate(payload) == snapshot
    # 落盘走的是 JSON 文本形态（``RunStore.save``），同一条往返也要成立。
    assert RunSnapshot.model_validate_json(snapshot.model_dump_json()) == snapshot


def test_fact_fields_are_real_model_fields_and_validate_shapes() -> None:
    """③ 有牙的反证：三字段是真字段、形状错即报错（防「键被 extra=ignore 吞掉」的假绿）。"""
    for name in _FACT_FIELDS:
        assert name in RunSnapshot.model_fields, f"{name} 没进 model_fields ⇒ 旧快照的键会被当垃圾吞掉"

    # 形态自检（不是牙）：pydantic v2 对可变默认本就深拷贝，这行恒真；真正的牙是上面那句
    # `name in RunSnapshot.model_fields`——没有它，「旧快照能读」对被 extra=ignore 吞掉的实现也恒真。
    first = RunSnapshot.model_validate(_legacy_payload())
    second = RunSnapshot.model_validate(_legacy_payload())
    assert first.commits is not second.commits

    # 形状不合法必须显性失败：若三字段没真加，这里的 extra 键只会被静默忽略、validate 照样成功。
    with pytest.raises(ValidationError):
        RunSnapshot.model_validate(_legacy_payload() | {"commits": "不是列表"})
    with pytest.raises(ValidationError):
        RunSnapshot.model_validate(_legacy_payload() | {"dirty_files": "两个"})


# ── 85.2（E85 R2）：采集器 engine/vcs_state.py ──────────────────────────────────────────────
#
# 采集器是**收尾路径**上的附属信息：真仓库要能取到事实，非 git / 失败要 0 次无谓 spawn 或
# 确定性空值 + 具名 WARNING。真 git 的用例一律现场造仓（`tmp_path`），不依赖宿主已有仓库。

_VCS_LOGGER = "heagent.engine.vcs_state"
_GIT_MISSING = shutil.which("git") is None


def _git(root: Path, *args: str) -> str:
    """在 ``root`` 上跑一条测试用 git 命令（真跑；失败即断言失败，别让夹具静默坏掉）。"""
    completed = subprocess.run(  # noqa: S603  # nosec B603 - 测试夹具，argv 为固定模板
        ["git", "-C", str(root), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0, f"git {' '.join(args)} failed: {completed.stderr.strip()}"
    return completed.stdout.strip()


def _commit(root: Path, message: str) -> str:
    """提交当前索引（空提交也允许），返回新 HEAD 的 sha。"""
    _git(
        root,
        "-c",
        "user.name=tester",
        "-c",
        "user.email=tester@example.com",
        "commit",
        "-m",
        message,
        "--allow-empty",
    )
    return _git(root, "rev-parse", "HEAD")


def _init_repo(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q")
    _commit(root, "chore: 初始化")


def _collect_failed_records(caplog: pytest.LogCaptureFixture) -> list[str]:
    """本进程内 ``vcs_state event=collect_failed`` 的消息体（用来断言 reason）。"""
    return [r.getMessage() for r in caplog.records if "vcs_state event=collect_failed" in r.getMessage()]


@pytest.mark.skipif(_GIT_MISSING, reason="宿主没有 git")
def test_collect_reports_commits_between_base_and_head(tmp_path: Path) -> None:
    """有基线的真仓库：``commits`` 只含区间内提交（时间序、TAB 分隔）、``dirty_files == 0``。"""
    repo = tmp_path / "repo"
    _init_repo(repo)
    base = _git(repo, "rev-parse", "HEAD")

    (repo / "a.txt").write_text("hello\n", encoding="utf-8")
    _git(repo, "add", "a.txt")
    first = _commit(repo, "feat(engine): 加一个文件")
    second = _commit(repo, "test(engine): 再来一条")

    state = collect_vcs_state(repo, base_head=base)

    assert state.base_head == base
    assert state.dirty_files == 0  # 采集成功且干净 ⇒ 0，不是 None
    assert state.commits == [f"{first}\tfeat(engine): 加一个文件", f"{second}\ttest(engine): 再来一条"]  # 时间序


@pytest.mark.skipif(_GIT_MISSING, reason="宿主没有 git")
def test_collect_without_base_head_keeps_commits_empty(tmp_path: Path) -> None:
    """未给基线：区间退化为 ``HEAD..HEAD`` ⇒ ``commits`` 为空，``base_head`` 取采集时的 HEAD。"""
    repo = tmp_path / "repo"
    _init_repo(repo)
    _commit(repo, "feat: 第二条")

    state = collect_vcs_state(repo)

    assert state.commits == []
    assert state.base_head == _git(repo, "rev-parse", "HEAD")
    assert state.dirty_files == 0


@pytest.mark.skipif(_GIT_MISSING, reason="宿主没有 git")
def test_collect_counts_dirty_files(tmp_path: Path) -> None:
    """``dirty_files`` = ``git status --porcelain`` 的行数（改一个已跟踪文件 + 一个未跟踪文件 ⇒ 2）。"""
    repo = tmp_path / "repo"
    _init_repo(repo)
    (repo / "tracked.txt").write_text("v1\n", encoding="utf-8")
    _git(repo, "add", "tracked.txt")
    _commit(repo, "feat: 已跟踪文件")

    (repo / "tracked.txt").write_text("v2\n", encoding="utf-8")
    (repo / "untracked.txt").write_text("new\n", encoding="utf-8")

    state = collect_vcs_state(repo)

    assert state.dirty_files == 2


def test_collect_on_non_git_workspace_never_spawns(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """非 git（无 ``.git``）：**0 次 spawn**、空值、不打 WARNING——那不是故障。"""
    calls: list[tuple[object, ...]] = []

    def _record(*args: object, **kwargs: object) -> None:
        calls.append(args)
        raise AssertionError("非 git 工作区不应 spawn git")

    monkeypatch.setattr(vcs_state_module.subprocess, "run", _record)

    with caplog.at_level(logging.WARNING, logger=_VCS_LOGGER):
        state = collect_vcs_state(tmp_path)

    assert state == VcsState()
    assert state.dirty_files is None  # 未采集，不是「干净」
    assert calls == []
    assert _collect_failed_records(caplog) == []


def test_collect_swallows_timeout_with_a_named_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """超时 ⇒ 空值 + ``reason=timeout`` 的 WARNING，绝不向上抛（收尾不得被采集拖失败）。"""
    (tmp_path / ".git").mkdir()  # 让它过「是不是 git」这一关，但真 git 一条都不跑

    def _timeout(*args: object, **kwargs: object) -> None:
        raise subprocess.TimeoutExpired(cmd="git", timeout=1)

    monkeypatch.setattr(vcs_state_module.subprocess, "run", _timeout)

    with caplog.at_level(logging.WARNING, logger=_VCS_LOGGER):
        state = collect_vcs_state(tmp_path)

    assert state == VcsState()
    assert state.dirty_files is None
    assert any(message.endswith("reason=timeout") for message in _collect_failed_records(caplog))


def test_collect_reports_missing_git_binary(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """宿主没有 git（``FileNotFoundError``）⇒ ``reason=no_git`` 的具名降级，不是静默。"""
    (tmp_path / ".git").mkdir()

    def _missing(*args: object, **kwargs: object) -> None:
        raise FileNotFoundError(2, "No such file or directory", "git")

    monkeypatch.setattr(vcs_state_module.subprocess, "run", _missing)

    with caplog.at_level(logging.WARNING, logger=_VCS_LOGGER):
        state = collect_vcs_state(tmp_path)

    assert state == VcsState()
    assert any(message.endswith("reason=no_git") for message in _collect_failed_records(caplog))


@pytest.mark.skipif(_GIT_MISSING, reason="宿主没有 git")
def test_collect_reports_error_when_repository_has_no_commit(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """``git init`` 之后没有提交（HEAD 未出生）：``rev-parse`` 非零退出 ⇒ 空值 + ``reason=error``。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")

    with caplog.at_level(logging.WARNING, logger=_VCS_LOGGER):
        state = collect_vcs_state(repo)

    assert state == VcsState()
    assert any(message.endswith("reason=error") for message in _collect_failed_records(caplog))


@pytest.mark.parametrize("timeout_seconds", [0, -1.0])
def test_collect_rejects_non_positive_timeout(tmp_path: Path, timeout_seconds: float) -> None:
    """``timeout_seconds <= 0`` 是调用方写错参数 ⇒ 显性 ``ValueError``（fail-loud，不降级为不超时）。"""
    with pytest.raises(ValueError, match="positive"):
        collect_vcs_state(tmp_path, timeout_seconds=timeout_seconds)


# ── 85.3（E85 R1+R2）：收尾接线（agent/run_persist.py）─────────────────────────────────────
#
# 端到端判据只跑 **StubProvider + 真 AgentLoop + 临时 git 仓库**：不调 provider、不起 HTTP。
# 两次采集的语义在这里承兑 —— 起点记 HEAD（区间左端）、收尾采一次写进快照三字段。


class _CommittingProvider:
    """一次回答即终局；首次 ``send`` 时在仓库里真提交一个文件（模拟「run 内的工作」）。"""

    def __init__(self, repo: Path | None = None) -> None:
        self._repo = repo
        self.committed_sha: str | None = None

    async def send(self, messages: Any, *, tools: Any = None) -> ProviderResponse:
        if self._repo is not None and self.committed_sha is None:
            (self._repo / "work.txt").write_text("done\n", encoding="utf-8")
            _git(self._repo, "add", "work.txt")
            self.committed_sha = _commit(self._repo, "feat: run 内的提交")
        return ProviderResponse(
            content="ok",
            usage=TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0),
            model="stub",
            finish_reason="stop",
        )

    async def stream(self, messages: Any, *, tools: Any = None) -> Any:
        yield await self.send(messages, tools=tools)

    def get_metadata(self) -> Any:
        from heagent.providers.base import ProviderMetadata

        return ProviderMetadata(name="stub", model="stub")


async def _run_once(tmp_path: Path, workspace: Path, provider: Any) -> RunSnapshot:
    """跑一次真 run 并读回落盘快照。

    ``context_dir`` 必须是**被测工作区**本身：``AgentLoop`` 造 ``RunContext`` 时把
    ``context_dir`` 当 ``workspace_root``（``loop.py`` 的 ``create_run_context(workspace_root=…)``），
    而采集器只认 ``run_context.workspace_root`` 下的 ``.git``。
    """
    store = RunStore(base_dir=str(tmp_path / "runs"))
    engine = EngineContainer(run_store=store, workspace_root=str(workspace))
    loop = AgentLoop(provider, engine=engine, context_dir=str(workspace), max_iterations=2)

    assert await loop.run("做点事") == "ok"
    snapshot = await store.load(loop.last_run_context.run_id)
    assert snapshot is not None, "收尾必须留下快照"
    return snapshot


@pytest.mark.skipif(_GIT_MISSING, reason="宿主没有 git")
@pytest.mark.usefixtures("clean_settings")
async def test_finish_run_records_vcs_facts_end_to_end(tmp_path: Path) -> None:
    """真 run（StubProvider）在临时仓库里提交一次 ⇒ 快照的 commits 反映该提交、dirty_files=0。"""
    repo = tmp_path / "repo"
    _init_repo(repo)
    base = _git(repo, "rev-parse", "HEAD")
    provider = _CommittingProvider(repo)

    snapshot = await _run_once(tmp_path, repo, provider)

    assert provider.committed_sha is not None, "StubProvider 没有制造 run 内提交，这条判据就是空转"
    assert snapshot.base_head == base, "base_head 必须是 run 起点的 HEAD（不是收尾时的 HEAD）"
    assert snapshot.commits == [f"{provider.committed_sha}\tfeat: run 内的提交"]
    assert snapshot.dirty_files == 0  # 采集成功且工作树干净


@pytest.mark.usefixtures("clean_settings")
async def test_finish_run_leaves_facts_unset_outside_a_repository(tmp_path: Path) -> None:
    """非 git 工作区：收尾不写「假的干净」——三字段保持默认（``dirty_files is None``）。"""
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    snapshot = await _run_once(tmp_path, workspace, _CommittingProvider())

    assert snapshot.commits == []
    assert snapshot.dirty_files is None
    assert snapshot.base_head is None


# ── 85.3 的起点特化：``current_head`` 只跑一条 ``rev-parse``（run 起点记基线用）──


@pytest.mark.skipif(_GIT_MISSING, reason="宿主没有 git")
def test_current_head_returns_the_head_sha(tmp_path: Path) -> None:
    """真仓库：返回值就是 ``rev-parse HEAD``（后续 ``commits`` 区间的左端）。"""
    repo = tmp_path / "repo"
    _init_repo(repo)

    assert current_head(repo) == _git(repo, "rev-parse", "HEAD")


def test_current_head_on_non_git_never_spawns(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """非 git：0 次 spawn、返回 ``None``、无 WARNING（与采集器同口径）。"""
    calls: list[tuple[object, ...]] = []

    def _record(*args: object, **kwargs: object) -> None:
        calls.append(args)
        raise AssertionError("非 git 工作区不应 spawn git")

    monkeypatch.setattr(vcs_state_module.subprocess, "run", _record)

    with caplog.at_level(logging.WARNING, logger=_VCS_LOGGER):
        assert current_head(tmp_path) is None

    assert calls == []
    assert _collect_failed_records(caplog) == []


def test_current_head_swallows_timeout(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """超时 ⇒ ``None`` + ``reason=timeout`` 的 WARNING（起点拿不到基线不许把 run 拖失败）。"""
    (tmp_path / ".git").mkdir()

    def _timeout(*args: object, **kwargs: object) -> None:
        raise subprocess.TimeoutExpired(cmd="git", timeout=1)

    monkeypatch.setattr(vcs_state_module.subprocess, "run", _timeout)

    with caplog.at_level(logging.WARNING, logger=_VCS_LOGGER):
        assert current_head(tmp_path) is None

    assert any(message.endswith("reason=timeout") for message in _collect_failed_records(caplog))


def test_current_head_rejects_non_positive_timeout(tmp_path: Path) -> None:
    """``timeout_seconds <= 0`` 与采集器同口径：``ValueError``。"""
    with pytest.raises(ValueError, match="positive"):
        current_head(tmp_path, timeout_seconds=0)
