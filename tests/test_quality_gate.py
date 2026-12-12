from __future__ import annotations

import re
import shlex
from pathlib import Path
from types import SimpleNamespace

import yaml

from scripts import quality_gate

REPO_ROOT = Path(__file__).resolve().parents[1]
CI_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"
PRE_COMMIT_CONFIG = REPO_ROOT / ".pre-commit-config.yaml"
#: 刻意**不**进默认本地门的 CI 步骤：需要联网查漏洞库（本地走 `--with-audit` 显式 opt-in）。
CI_ONLY_TOOLS = {"pip-audit"}
#: CI lint job 的静态检查工具：每一条都必须在本地门里有等价入口。
STATIC_TOOLS = {"ruff", "mypy", "bandit"}


def test_quality_gate_stops_on_first_failure(monkeypatch) -> None:
    commands = (("first", ["first"]), ("second", ["second"]))
    calls: list[list[str]] = []

    def fake_run(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(returncode=7)

    monkeypatch.setattr(quality_gate, "COMMANDS", commands)
    monkeypatch.setattr(quality_gate.subprocess, "run", fake_run)

    assert quality_gate.main() == 7
    assert calls == [["first"]]


def test_quality_gate_reports_missing_executable(monkeypatch) -> None:
    monkeypatch.setattr(quality_gate, "COMMANDS", (("missing", ["missing"]),))

    def fake_run(command, **kwargs):
        raise OSError("not found")

    monkeypatch.setattr(quality_gate.subprocess, "run", fake_run)
    assert quality_gate.main() == 1


def _module_form(command: list[str]) -> list[str]:
    """``python -m tool ...`` 归一成 ``tool ...``，便于和 CI 的裸命令比对。"""
    if len(command) >= 3 and command[1] == "-m":
        return command[2:]
    return command


def _covers(ci_command: list[str], local_command: list[str]) -> bool:
    """较短一方是较长一方的前缀即视为覆盖（本地门允许比 CI 多扫目录）。"""
    shorter, longer = sorted((ci_command, local_command), key=len)
    return longer[: len(shorter)] == shorter


def _lint_job_commands() -> list[list[str]]:
    """切出 `ci.yml` 中 `lint` job 的全部 `run:` 命令行（已切词）。"""
    commands: list[list[str]] = []
    inside = False
    for line in CI_WORKFLOW.read_text(encoding="utf-8").splitlines():
        if re.fullmatch(r"  lint:\s*", line):
            inside = True
            continue
        if inside and re.match(r"  \S", line):
            break
        if not inside:
            continue
        match = re.match(r"\s+run:\s*(\S.*?)\s*$", line)
        if match:
            commands.append(shlex.split(match.group(1)))
    assert commands, f"未能从 {CI_WORKFLOW} 解析出 lint job 的 run 步骤"
    return commands


def _local_commands() -> list[list[str]]:
    return [_module_form(list(command)) for _label, command in quality_gate.COMMANDS]


def test_local_gate_contains_every_ci_static_step() -> None:
    """本地门必须覆盖 CI lint 的静态检查步骤。

    漏一条就能出现「本地全绿 / CI 全红」——lint job 是 fail-fast 源头，它会连带让
    test 矩阵、coverage、goal-smoke、benchmark 全部跳过（2026-10-23 实测过一次）。
    """
    ci_commands = [_module_form(command) for command in _lint_job_commands()]
    static_commands = [command for command in ci_commands if command[0] in STATIC_TOOLS]
    parsed_tools = {command[0] for command in static_commands}
    assert parsed_tools == STATIC_TOOLS, f"CI lint job 的静态检查工具解析不全：{sorted(parsed_tools)}"

    local_commands = _local_commands()
    missing = [
        " ".join(ci_command)
        for ci_command in static_commands
        if not any(_covers(ci_command, local_command) for local_command in local_commands)
    ]
    assert missing == [], f"本地质量门缺少 CI lint 的等价步骤：{missing}"


def test_ci_only_steps_are_intentional() -> None:
    """豁免清单不许变成僵尸：点名的工具仍在 CI 里，且确实没进本地门。"""
    ci_tools = {command[0] for command in (_module_form(command) for command in _lint_job_commands())}
    local_tools = {command[0] for command in _local_commands()}
    assert ci_tools >= CI_ONLY_TOOLS, f"豁免项已不在 CI 中：{sorted(CI_ONLY_TOOLS - ci_tools)}"
    leaked = sorted(CI_ONLY_TOOLS & local_tools)
    assert not leaked, f"豁免项已进本地门，请移出 CI_ONLY_TOOLS：{leaked}"


# --------------------------------------------------------------------------- S-5：双向一致判据


def _lint_job_commands_with_lines() -> list[tuple[int, list[str]]]:
    """同 :func:`_lint_job_commands`，但保留 `ci.yml` 行号——失败信息必须能点名到行。"""
    commands: list[tuple[int, list[str]]] = []
    inside = False
    for lineno, line in enumerate(CI_WORKFLOW.read_text(encoding="utf-8").splitlines(), start=1):
        if re.fullmatch(r"  lint:\s*", line):
            inside = True
            continue
        if inside and re.match(r"  \S", line):
            break
        if not inside:
            continue
        match = re.match(r"\s+run:\s*(\S.*?)\s*$", line)
        if match:
            commands.append((lineno, shlex.split(match.group(1))))
    assert commands, f"未能从 {CI_WORKFLOW} 解析出 lint job 的 run 步骤"
    return commands


def _spec(command: list[str]) -> tuple[str, str, frozenset[str]]:
    """把一条命令归一成 ``(工具, 动作, 路径集合)``，用于**结构化**比对。

    刻意不做整行字符串比对：那种判据会把空格、引号、参数顺序一起锁死，任何无害排版改动
    都变红，最后只能加白名单——本仓已记录过「放行表变成僵尸白名单」的教训。
    """
    normalized = _module_form(list(command))
    tool, rest = normalized[0], normalized[1:]
    if tool == "ruff":
        action = rest[0] if rest and not rest[0].startswith("-") else ""
        paths = {token.rstrip("/") for token in rest[1:] if not token.startswith("-")}
    else:  # mypy / bandit：动作维度无意义，只比目标集合
        action = ""
        paths = {token.rstrip("/") for token in rest if not token.startswith("-")}
    return tool, action, frozenset(paths)


def test_local_and_ci_static_commands_are_identical() -> None:
    """S-5：本地六门与 CI lint job 的静态命令必须**双向**一致，且每门两侧各出现恰好一次。

    为什么不能只做「CI ⊆ 本地」的单向包含（既有 :func:`test_local_gate_contains_every_ci_static_step`
    就是单向的）：单向包含下，本地删一台门、或 CI 多出台门，都不会变红。
    为什么不用白名单：需要不同的项（如 ``python -m bandit`` vs ``bandit``）由 :func:`_spec`
    归一成一个规范形，归一函数本身失效时会变红，而不是被放过。
    """
    # 键是 (工具, 动作)——`ruff check` 与 `ruff format --check` 是两台门，不能按工具合并。
    ci_by_gate: dict[tuple[str, str], list[tuple[int, tuple[str, str, frozenset[str]]]]] = {}
    for lineno, command in _lint_job_commands_with_lines():
        spec = _spec(command)
        if spec[0] in STATIC_TOOLS:
            ci_by_gate.setdefault((spec[0], spec[1]), []).append((lineno, spec))

    local_by_gate: dict[tuple[str, str], list[tuple[str, str, frozenset[str]]]] = {}
    for _label, command in quality_gate.COMMANDS:
        spec = _spec(list(command))
        if spec[0] in STATIC_TOOLS:
            local_by_gate.setdefault((spec[0], spec[1]), []).append(spec)

    gates = sorted(set(ci_by_gate) | set(local_by_gate))
    assert gates, "两侧都没有解析出任何静态门"
    for gate in gates:
        label = " ".join(part for part in gate if part)
        ci_entries = ci_by_gate.get(gate, [])
        local_entries = local_by_gate.get(gate, [])
        assert len(ci_entries) == 1, f"CI lint job 中 `{label}` 应恰好 1 条，实际 {len(ci_entries)}"
        assert len(local_entries) == 1, f"本地门中 `{label}` 应恰好 1 条，实际 {len(local_entries)}"

        lineno, ci_spec = ci_entries[0]
        local_spec = local_entries[0]
        only_ci = ci_spec[2] - local_spec[2]
        only_local = local_spec[2] - ci_spec[2]
        if not only_ci and not only_local:
            continue
        raise AssertionError(
            f"门 `{label}` 两侧路径集合不一致：\n"
            f"  本地 = {sorted(local_spec[2])}\n"
            f"  CI   = {sorted(ci_spec[2])}（.github/workflows/ci.yml:{lineno}）\n"
            f"  仅在本地存在：{sorted(only_local) or '（无）'}\n"
            f"  仅在 CI 存在：{sorted(only_ci) or '（无）'}"
        )


def test_consistency_judge_has_no_whitelist() -> None:
    """S-5：「无白名单」要可证——静态门不得出现在任何豁免清单里。

    这条防的是「下次有人不一致就加个例外」的路径依赖：只要静态工具跟豁免集有交集，
    一致性判据就等于被绕开了。
    """
    overlap = STATIC_TOOLS & CI_ONLY_TOOLS
    assert not overlap, f"静态门出现在豁免清单：{sorted(overlap)}"
    assert len(STATIC_TOOLS) >= 3, f"静态门集合疑似被削减：{sorted(STATIC_TOOLS)}"


# ── 运行态目录子进程泄漏守卫 ──


def test_diff_runtime_state_detects_add_modify_delete() -> None:
    before = {".heagent/runs/a.json": (10, 100), ".heagent/cron/jobs.json": (20, 200)}
    after = {".heagent/runs/a.json": (15, 105), ".heagent/runs/new.json": (30, 300)}
    assert quality_gate.diff_runtime_state(before, after) == [
        "- .heagent/cron/jobs.json",
        "~ .heagent/runs/a.json",
        "+ .heagent/runs/new.json",
    ]
    assert quality_gate.diff_runtime_state(before, dict(before)) == []


def test_quality_gate_fails_when_repo_runtime_state_mutates(monkeypatch, tmp_path: Path, capsys) -> None:
    """模拟子进程测试向仓库 ``.heagent/runs/`` 漏写文件，门禁必须判红并点名路径。"""
    monkeypatch.setattr(quality_gate, "ROOT", tmp_path)
    monkeypatch.setattr(quality_gate, "COMMANDS", (("fake-pytest", ["pytest"]),))

    def fake_run(command, **kwargs):
        leaked = tmp_path / ".heagent" / "runs" / "leaked.json"
        leaked.parent.mkdir(parents=True, exist_ok=True)
        leaked.write_text("{}", encoding="utf-8")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(quality_gate.subprocess, "run", fake_run)
    assert quality_gate.main() == 1
    assert ".heagent/runs/leaked.json" in capsys.readouterr().err


def test_check_runtime_state_clean_catches_leaked_file(tmp_path: Path, capsys) -> None:
    assert quality_gate.check_runtime_state_clean(tmp_path) == 0
    leaked = tmp_path / ".heagent" / "memory" / "MEMORY.md"
    leaked.parent.mkdir(parents=True, exist_ok=True)
    leaked.write_text("leaked", encoding="utf-8")
    assert quality_gate.check_runtime_state_clean(tmp_path) == 1
    assert ".heagent/memory/MEMORY.md" in capsys.readouterr().err


# ── pre-commit ↔ CI lint 双向一致守卫 ──

_PRE_COMMIT_DIR_PATTERN = re.compile(r"^\^\((?P<dirs>[a-zA-Z0-9_|]+)\)/$")
_CI_LOCAL_SCRIPT_GATES = (
    "scripts/static_contract_check.py",
    "scripts/contract_snapshot.py",
)


def _extract_local_hooks(config: dict[str, object]) -> dict[str, dict[str, object]]:
    """提取 `.pre-commit-config.yaml` 中 `repo: local` 的 hook 映射（id → hook 配置）。"""
    hooks: dict[str, dict[str, object]] = {}
    repos = config.get("repos")
    if not isinstance(repos, list):
        return hooks
    for repo in repos:
        if isinstance(repo, dict) and repo.get("repo") == "local":
            for hook in repo.get("hooks", []):
                if isinstance(hook, dict) and isinstance(hook.get("id"), str):
                    hooks[hook["id"]] = hook
    return hooks


def _hook_target_paths(hook: dict[str, object]) -> frozenset[str]:
    """解析 local hook 覆盖的顶层目录集合。

    - ``pass_filenames: false`` 的工具（mypy / bandit）：目标路径必须显式写在 ``entry`` + ``args`` 中
      （否则像历史 ``bandit -r -ll`` 缺 ``src/`` 会直接退出码 2 崩溃）。
    - 逐文件模式（ruff-check / ruff-format）：目录集合由 ``files: ^(a|b|...)/`` 锚定。
    """
    if hook.get("pass_filenames") is False:
        tokens = shlex.split(str(hook.get("entry", ""))) + [str(a) for a in (hook.get("args") or [])]
        normalized = _module_form(tokens)
        return _spec(normalized)[2]
    files_regex = str(hook.get("files", ""))
    match = _PRE_COMMIT_DIR_PATTERN.match(files_regex)
    if match is None:
        return frozenset()
    return frozenset(match.group("dirs").split("|"))


def _pre_commit_parity_problems(config: dict[str, object], ci_commands: list[list[str]]) -> list[str]:
    """校对 `.pre-commit-config.yaml` 的 local hooks 与 CI `lint` job 的静态门和脚本门。"""
    problems: list[str] = []
    local_hooks = _extract_local_hooks(config)

    hook_id_for_gate = {
        ("ruff", "check"): "ruff-check",
        ("ruff", "format"): "ruff-format",
        ("mypy", ""): "mypy",
        ("bandit", ""): "bandit",
    }
    ci_specs: dict[tuple[str, str], frozenset[str]] = {}
    for cmd in ci_commands:
        spec = _spec(cmd)
        if (spec[0], spec[1]) in hook_id_for_gate:
            ci_specs[(spec[0], spec[1])] = spec[2]

    for gate, hook_id in hook_id_for_gate.items():
        if gate not in ci_specs:
            problems.append(f"CI lint 缺少静态门 {gate}")
            continue
        hook = local_hooks.get(hook_id)
        if hook is None:
            problems.append(f".pre-commit-config.yaml 缺少 local hook `{hook_id}`")
            continue
        hook_paths = _hook_target_paths(hook)
        if hook_paths != ci_specs[gate]:
            problems.append(
                f"pre-commit hook `{hook_id}` 覆盖路径 {sorted(hook_paths)} "
                f"!= CI {sorted(ci_specs[gate])}（若 pass_filenames=false 请检查 args 目标路径）"
            )

    entries = [str(hook.get("entry", "")) for hook in local_hooks.values()]
    for script in _CI_LOCAL_SCRIPT_GATES:
        if any(script in cmd for cmd in ci_commands) and not any(script in entry for entry in entries):
            problems.append(f".pre-commit-config.yaml 缺少 CI 脚本门 `{script}`")

    return problems


def test_pre_commit_static_hooks_match_ci_lint() -> None:
    """`.pre-commit-config.yaml` 的静态门与脚本门必须与 CI `lint` job 对齐。"""
    config = yaml.safe_load(PRE_COMMIT_CONFIG.read_text(encoding="utf-8"))
    problems = _pre_commit_parity_problems(config, _lint_job_commands())
    assert problems == [], "pre-commit 与 CI lint 存在漂移：\n  " + "\n  ".join(problems)


def test_pre_commit_parity_catches_past_drift() -> None:
    """注入反证：复现 `.pre-commit-config.yaml` 历史三处真实漂移，守卫必须逐条转红。"""
    base = yaml.safe_load(PRE_COMMIT_CONFIG.read_text(encoding="utf-8"))
    ci_commands = _lint_job_commands()

    # 反证 1：历史 ruff-check 漏扫 scripts/（曾为 ^(src|tests|examples)/）
    bad_ruff = yaml.safe_load(PRE_COMMIT_CONFIG.read_text(encoding="utf-8"))
    _extract_local_hooks(bad_ruff)["ruff-check"]["files"] = "^(src|tests|examples)/"
    ruff_problems = _pre_commit_parity_problems(bad_ruff, ci_commands)
    assert any("ruff-check" in msg and "scripts" in msg for msg in ruff_problems), ruff_problems

    # 反证 2：历史 bandit 在 pass_filenames=false 下漏写 src/（实际报退出码 2）
    bad_bandit = yaml.safe_load(PRE_COMMIT_CONFIG.read_text(encoding="utf-8"))
    _extract_local_hooks(bad_bandit)["bandit"]["args"] = ["-r", "-ll"]
    bandit_problems = _pre_commit_parity_problems(bad_bandit, ci_commands)
    assert any("bandit" in msg for msg in bandit_problems), bandit_problems

    # 反证 3：缺少 CI 的 static_contract_check.py 脚本门
    bad_scripts = yaml.safe_load(PRE_COMMIT_CONFIG.read_text(encoding="utf-8"))
    for repo in bad_scripts["repos"]:
        if repo.get("repo") == "local":
            repo["hooks"] = [h for h in repo["hooks"] if h.get("id") != "static-contract-check"]
    script_problems = _pre_commit_parity_problems(bad_scripts, ci_commands)
    assert any("static_contract_check.py" in msg for msg in script_problems), script_problems

    # 确认当前配置本身为绿
    assert _pre_commit_parity_problems(base, ci_commands) == []
