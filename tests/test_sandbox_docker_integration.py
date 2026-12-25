"""Epic 53 期一 Story 53-2：DockerRunner 真实 daemon 链路（``integration`` 标记）。

CI 无 docker（docs/architecture/README.md 五：控制台 UI 同款限制），常规 ``pytest`` 跳过；本机跑：
``pytest -m integration tests/test_sandbox_docker_integration.py``。镜像缺失时用例自行
构建（默认基座 digest，直连不可达时回退 daocloud 镜像源——见 docker/sandbox/Dockerfile）。
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

IMAGE = "heagent-sandbox:3.11"
DOCKERFILE_DIR = str(Path(__file__).resolve().parents[1] / "docker" / "sandbox")
MIRROR_BASE = "docker.m.daocloud.io/library/python:3.11-slim"


def _daemon_ok() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        probe = subprocess.run(
            ["docker", "version", "--format", "{{.Server.Version}}"], capture_output=True, timeout=10
        )
        return probe.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _ensure_image() -> None:
    """镜像缺席则构建：默认 digest 基座失败（直连不可达）时回退镜像源基座。两路都有界。"""
    probe = subprocess.run(  # noqa: S603
        ["docker", "image", "inspect", IMAGE],
        capture_output=True,
        timeout=30,
    )
    if probe.returncode == 0:
        return
    build = subprocess.run(  # noqa: S603
        ["docker", "build", "-q", "-t", IMAGE, DOCKERFILE_DIR],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    if build.returncode != 0:
        build = subprocess.run(  # noqa: S603
            ["docker", "build", "-q", "--build-arg", f"BASE={MIRROR_BASE}", "-t", IMAGE, DOCKERFILE_DIR],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=600,
        )
    assert build.returncode == 0, f"sandbox image build failed: {(build.stderr or build.stdout)[-500:]}"


requires_daemon = pytest.mark.skipif(not _daemon_ok(), reason="docker daemon unavailable")


@requires_daemon
async def test_real_exec_and_workspace_mount(tmp_path: Path):  # 真实执行 + 挂载链路
    _ensure_image()
    from heagent.tools.sandbox import DockerRunner, bind_sandbox_workspace

    (tmp_path / "hello.txt").write_text("mount-ok", encoding="utf-8")
    runner = DockerRunner(image=IMAGE)
    assert runner.available
    with bind_sandbox_workspace(tmp_path):
        result = await runner.run("cat /workspace/hello.txt && git --version", timeout=60)
    assert "exit_code=0" in result
    assert "mount-ok" in result
    assert "git version" in result


@requires_daemon
async def test_real_network_isolation_by_default():  # 默认 --network=none 真实阻断出站
    _ensure_image()
    from heagent.tools.sandbox import DockerRunner

    runner = DockerRunner(image=IMAGE)
    result = await runner.run(
        "python -c \"import socket; socket.create_connection(('1.1.1.1', 53), timeout=3)\"",
        timeout=60,
    )
    # 区分「网络被阻断」与「docker 层坏/挂死」——容器命令必须真实到达并
    # 以非零码退出（连接失败签名），且不得是超时形态（挂死 ≠ 阻断实证）。
    assert not result.startswith("exit_code=-1"), f"probe hung until timeout, not blocked: {result[:200]}"
    assert "exit_code=0" not in result
    assert "docker:" not in result.lower(), f"docker-layer error, not isolation proof: {result[:200]}"


@requires_daemon
async def test_real_timeout_cleans_up_container():  # 真实链路的超时清理
    """超时路径真杀容器：短超时跑长命命令后，``heagent-*`` 无 running 残留（判据 7/8 的桩测不到真实 argv）。"""
    _ensure_image()
    from heagent.tools.sandbox import DockerRunner

    runner = DockerRunner(image=IMAGE)
    result = await runner.run("sleep 30", timeout=2)
    assert result.startswith("exit_code=-1"), f"expected timeout shape: {result[:120]}"
    probe = subprocess.run(  # noqa: S603
        ["docker", "ps", "--filter", "name=heagent-", "--filter", "status=running", "-q"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    assert probe.returncode == 0 and probe.stdout.strip() == "", (
        f"orphan running container after timeout: {probe.stdout!r}"
    )


@requires_daemon
async def test_real_env_isolation(monkeypatch: pytest.MonkeyPatch):  # 容器边界 env 隔离
    _ensure_image()
    from heagent.tools.sandbox import DockerRunner

    monkeypatch.setenv("HEAGENT_SENTINEL", "host-leak")
    runner = DockerRunner(image=IMAGE)
    result = await runner.run('test -z "$HEAGENT_SENTINEL" && echo clean', timeout=60)
    assert "exit_code=0" in result
    assert "clean" in result


@requires_daemon
async def test_real_pids_limit_is_enforced():  # --pids-limit 真实生效
    """限额不是「argv 里有旗标」就算数：受限容器内粗粒度 fork 必须被打断（非零退出）。

    判据 14 只钉 argv 形状（替身），本条证「旗标确实约束了容器」。
    """
    _ensure_image()
    from heagent.tools.sandbox import DockerRunner

    runner = DockerRunner(image=IMAGE, nproc_limit=8)
    # 反复 fork 直到失败：限额生效时 shell 拿不到新进程，最终以非零码退出。
    result = await runner.run(
        "i=0; while [ $i -lt 50 ]; do sleep 2 & i=$((i+1)); done; wait; echo survived",
        timeout=60,
    )
    assert "survived" not in result, f"pids limit not enforced: {result[:300]}"
    assert not result.startswith("exit_code=0")


@requires_daemon
async def test_real_memory_limit_is_enforced():  # --memory 真实生效
    """受限内存下分配超额内存必须被杀（OOM），而非静默成功。"""
    _ensure_image()
    from heagent.tools.sandbox import DockerRunner

    runner = DockerRunner(image=IMAGE, memory_limit_mb=64)
    result = await runner.run(
        'python -c "x = bytearray(512 * 1024 * 1024); print(len(x))"',
        timeout=60,
    )
    assert "exit_code=0" not in result, f"memory limit not enforced: {result[:300]}"
    assert "536870912" not in result, "allocation of 512MiB succeeded under a 64MiB cap"


@requires_daemon
async def test_real_hardening_flags_apply():  # cap-drop / 非 root 用户真实生效
    """硬化旗标须在容器内可观测：非 root 用户 + 零有效 capability + 无法写系统路径。

    三条各自独立断言（不靠「整条命令非零退出」间接推断——末尾 `echo` 会把退出码抹成 0）。
    """
    _ensure_image()
    from heagent.tools.sandbox import DockerRunner

    runner = DockerRunner(image=IMAGE)
    result = await runner.run(
        'id -u; id -un; grep "^CapEff" /proc/self/status; touch /etc/probe && echo WROTE || echo DENIED',
        timeout=60,
    )
    assert "exit_code=0" in result, f"probe command itself failed: {result[:300]}"
    lines = [line.strip() for line in result.splitlines()]
    # ① 非 root：uid 非 0 且用户名为沙箱用户
    assert lines[lines.index("stdout:") + 1] != "0", f"running as root in container: {lines[:6]}"
    assert "sandbox" in lines, f"expected non-root sandbox user: {lines[:6]}"
    # ② --cap-drop=ALL：有效 capability 位图全零
    assert any(line == "CapEff:\t0000000000000000" or line.startswith("CapEff:\t0000") for line in lines), (
        f"capabilities not dropped: {lines[:8]}"
    )
    # ③ 非 root ⇒ 系统路径不可写
    assert "DENIED" in result and "WROTE" not in result, f"write to /etc succeeded: {result[:300]}"


# 只读覆盖挂载的失败签名：内核 EROFS 的三种常见措辞（内核 / GNU 工具 / 容器内 ``dash``）。
# 判据必须**看到**其中之一——只判 ``rc != 0`` 会让「容器用户对宿主文件没有写权限」
# （Permission denied）冒充「只读挂载生效」，那正是 AD-84-2 要证伪的假绿（in-depth：两个只读面
# 各自要求自己的签名，见 _git_metadata_probe_problems）。
_READONLY_TOKENS: tuple[str, ...] = ("Read-only file system", "Read-only file", "EROFS")
# 容器命令的分段标记：三段各自的输出必须能**按段**定位（整份 result 上搜会跨段借签名）。
_PROBE_MARKER = "==="
# 每段收尾的 ``<name>_rc=`` 行名；缺任一行即「探针没跑全」（daemon 降级 / 超时）。
_PROBE_RC_KEYS: tuple[str, ...] = ("hooks", "config", "config_write", "commit")


def _probe_segment(result: str, name: str) -> list[str]:
    """取容器输出里 ``===<name>===`` 标记之后、下一个 ``===`` 标记之前的行（缺标记 ⇒ 空表）。

    三段串进同一条 ``sh -c`` 后整体 ``exit_code`` 只反映末段、中间段失败会被末尾 ``echo`` 抹平，
    故每段显式打标记并以 ``*_rc=`` 行收尾。判据**必须**按段定位：只在整份 result 上搜只读串时，
    「① 段 Permission denied、② 段 Read-only」会让 ① 假通过。
    """
    marker = f"{_PROBE_MARKER}{name}{_PROBE_MARKER}"
    lines = result.splitlines()
    if marker not in lines:
        return []
    segment: list[str] = []
    for line in lines[lines.index(marker) + 1 :]:
        if line.startswith(_PROBE_MARKER) and line.endswith(_PROBE_MARKER):
            break
        segment.append(line)
    return segment


def _probe_rcs(result: str) -> dict[str, int]:
    """抽 ``<段名>_rc=<数字>`` 行——三段判据各用各自的 rc，互不遮蔽。

    实际是 4 个 key：`config` 段承载两条写路径（`config` + `config_write`），故 key 数多于段数。
    """
    rcs: dict[str, int] = {}
    for line in result.splitlines():
        key, sep, value = line.partition("_rc=")
        if sep and key.isidentifier() and value.isdigit():
            rcs[key] = int(value)
    return rcs


def _git_metadata_probe_problems(result: str) -> list[str]:
    """AD-84-2 三段判据的问题清单（空 = 全绿）；只吃文本 ⇒ 无 docker 也能离线复算断言逻辑。"""
    rcs = _probe_rcs(result)
    problems = [f"缺 {name}_rc=（daemon 降级 / 超时？）" for name in _PROBE_RC_KEYS if name not in rcs]
    if problems:
        return problems

    # ① .git/hooks 只读覆盖挂载：写 hook 由内核拒（EROFS），不是 git 自身行为。
    #    只读签名限定在**含 pre-commit 的那一行**——整份 result 搜会把 ② 段的 Read-only 借来。
    hooks_segment = _probe_segment(result, "hooks")
    if rcs["hooks"] == 0:
        problems.append("写 .git/hooks/pre-commit 成功 ⇒ hooks 只读覆盖挂载缺失")
    elif not any("pre-commit" in line and any(token in line for token in _READONLY_TOKENS) for line in hooks_segment):
        problems.append(f"hooks 段无只读签名（Permission denied 不能冒充只读挂载）: {hooks_segment}")

    # ② .git/config 只读：git 的写路径与直接追加**都**须失败，且 config 段须出现只读签名
    #    ——只看 rc 会让 Permission denied 冒充只读挂载。
    config_segment = _probe_segment(result, "config")
    if rcs["config"] == 0:
        problems.append("git config --local 写成功 ⇒ config 只读挂载缺失")
    if rcs["config_write"] == 0:
        problems.append(".git/config 直接追加写成功 ⇒ config 只读挂载缺失")
    if not any(token in line for line in config_segment for token in _READONLY_TOKENS):
        problems.append(f"config 段无只读签名（Permission denied 不能冒充只读挂载）: {config_segment}")

    # ③ INV-5 的反面：只读面没打死 git——容器内 add + commit 必须真成功
    #    （干净工作树上 git commit 会以「nothing to commit」非零退出，故 ③ 段先造真实改动）。
    if rcs["commit"] != 0:
        problems.append("容器内 add/commit 未成功 ⇒ INV-5 回归")
    if "nothing to commit" in result:
        problems.append("commit 前工作树是干净的 ⇒ ③ 段没造真实改动")
    return problems


@requires_daemon
async def test_real_git_metadata_mounts_are_read_only(tmp_path: Path):
    """AD-84-2 真容器判据：只读面挡住危险元数据，而 ``git add`` / ``git commit`` 仍可用（INV-5）。

    宿主 ``git init`` 造真仓库后再进容器，才真实反映「容器写宿主 git 元数据」的威胁模型。
    三段判据各用 ``*_rc=`` 行独立断言：三段串进同一条 ``sh -c`` 后，整体 ``exit_code`` 只反映末段，
    中间段失败会被末尾 ``echo`` 抹平；故每段打 ``===<段名>===`` 标记，判据按段定位
    （:func:`_git_metadata_probe_problems` 只吃文本 ⇒ 无 docker 也能离线复算断言逻辑）。

    两个只读面各要求**自己的**只读签名（防假绿）：① 只认含 ``pre-commit`` 的那一行、② 只认 config
    段内——否则「容器用户对宿主文件无写权限」的 ``Permission denied`` 会让 ``rc != 0`` 冒充只读挂载。
    ③ 段先 ``echo t > t.txt`` 造真实改动再 add/commit：基线仓库已在宿主提交过，干净工作树上
    ``git commit`` 必然以 ``nothing to commit`` 非零退出 ⇒ 实现正确时也必红。

    容器内直接运行 Git，并通过 Python 子进程核对工作区信任配置。

    宿主前提（缺则显性 skip，不计入判据）：① 宿主有 `git`（造基线仓库）；② 宿主属主与容器
    ``sandbox`` uid 对齐（Linux 宿主上不齐会让 ③ 段的 `git add` 因权限失败——那是环境红，不是
    INV-5 回归；Windows / Docker Desktop 的 9p 映射天然满足）。
    """
    _ensure_image()
    if shutil.which("git") is None:  # 宿主无 git ⇒ 造不出基线仓库，显性 skip（别报成 INV-5 回归）
        pytest.skip("host git unavailable")
    from heagent.tools.sandbox import DockerRunner, bind_sandbox_workspace

    def host_git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603
            ["git", "-c", "safe.directory=*", *args],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )

    # 基线：确系 git 仓库且有提交（否则 ③ 的 commit 判不出「只读面没打死 git」）
    init = host_git("init")
    assert init.returncode == 0, f"host git init failed: {init.stderr[-500:]}"
    (tmp_path / "README.md").write_text("base\n", encoding="utf-8")
    staged = host_git("add", "-A")
    assert staged.returncode == 0, f"host git add failed: {staged.stderr[-500:]}"
    base = host_git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-m", "base")
    assert base.returncode == 0, f"host git commit failed: {base.stderr[-500:]}"

    command = (
        "git status --porcelain || exit 1\n"
        "python -c 'import subprocess; "
        'print("trusted=" + subprocess.check_output(["git", "config", "--get", "safe.directory"], text=True).strip())'
        "' || exit 1\n"
        "echo ===hooks===\n"
        '( echo x > .git/hooks/pre-commit ) 2>&1; echo "hooks_rc=$?"\n'
        "echo ===config===\n"
        'git config --local core.pager cat 2>&1; echo "config_rc=$?"\n'
        # 直接追加是 config 挂载最朴素的写路径，失败文案由内核给定（必带只读签名）；git 自己的
        # lock + rename 文案随版本变化，只当 rc 来源、不当签名来源。
        '( echo "core.pager = cat" >> .git/config ) 2>&1; echo "config_write_rc=$?"\n'
        "echo ===commit===\n"
        # 先造真实改动：干净工作树上 commit 必以「nothing to commit」非零退出（F1 回归形态）。
        "( echo t > t.txt && git add -A && "
        "git -c user.name=t -c user.email=t@example.com commit -m t ) 2>&1; "
        'echo "commit_rc=$?"\n'
    )
    runner = DockerRunner(image=IMAGE)
    with bind_sandbox_workspace(tmp_path):
        result = await runner.run(command, timeout=120)

    assert "dubious ownership" not in result.lower(), (
        "git blocked by ownership, not mounts（若是 Permission denied，先查宿主属主与容器 uid 是否对齐，"
        f"见 docs/guides/sandbox.md §6）: {result[:300]}"
    )
    assert "trusted=/workspace" in result.splitlines(), result
    problems = _git_metadata_probe_problems(result)
    assert problems == [], f"AD-84-2 只读面未达成 {problems}\n--- container output ---\n{result[:1500]}"

    # 宿主侧双网（与上面的 rc / 文案判据互不替代）：容器的写**没有**落到宿主文件上，且 ③ 的
    # commit 在宿主侧可见——「只读挂载真生效」+「只读面没打死 git」的独立证据。
    assert not (tmp_path / ".git" / "hooks" / "pre-commit").exists(), "container write reached host .git/hooks"
    host_config = (tmp_path / ".git" / "config").read_text(encoding="utf-8")
    assert "pager" not in host_config, "container write reached host .git/config"
    log = host_git("log", "-1", "--format=%s")
    assert log.returncode == 0 and log.stdout.strip() == "t", f"container commit not visible on host: {log.stdout!r}"
