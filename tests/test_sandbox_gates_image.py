"""门禁派生镜像的文本契约（`docker/sandbox/Dockerfile.gates` + `scripts/build_sandbox_gates.ps1`）。

**为什么需要它**：容器沙箱默认镜像只装 `git` + `ca-certificates`、容器固定 `--network=none`
⇒ 容器内装不上 pytest / ruff / mypy，门禁只能在宿主跑。派生镜像把这个缺口补上，但补的方式
很容易悄悄退化成「第二份依赖真源」或「以 root 收尾的镜像」，两者都不会有任何运行时报警：

1. **依赖真源唯一**：镜像只能 `-r requirements.lock` 装，不得复制 `pyproject.toml` 的版本窗口
   （如 `pytest>=8.0,<10`）。复制之后「区间约束」与「镜像里的实际版本」各存一份真相，lock 过期
   时没人知道镜像测的是哪个版本。
2. **基础镜像与运行期默认值同源**：`ARG BASE` 的默认值必须等于 `tools/sandbox/docker.py` 的
   `DEFAULT_IMAGE`——否则「脚本建出来的镜像」与「heagent 实际去起的镜像」会分叉。
3. **不以 root 收尾**：基础镜像与 `docker.py` 都以 `sandbox` 用户运行，派生镜像最后一条 `USER`
   必须回到 `sandbox`，否则容器内命令变成 root-in-container。
4. **源码不进镜像**：构建上下文是仓库根但镜像里没有源码的安装形态，靠 `ENV PYTHONPATH` 指向
   挂载的工作区；`pip install -e .` 在构建期只会装出空壳。
5. **镜像与 lock 不许静默分叉**：label 记 lock 摘要、脚本回读比对，摘要不一致必须重建；
   只查「tag 存在」会让镜像测的版本与 lock 各走一路，而自检仍然全绿。
6. **失败路径退出码可分**：`$ErrorActionPreference='Stop'` 下 `Write-Error` 是终止性错误，
   紧随其后的 `exit N` 会成死代码 ⇒ 一律走 `Stop-Gates` 显式 `exit`（1 = 前置/构建，2 = 自检）。
7. **覆盖面只写真的能跑的**：`mkdocstrings` 不进依赖树 ⇒ 容器里 `mkdocs build --strict` 必红，
   文档与 `.env.example` 不得把它算进门禁覆盖面。

本文件只做**文本断言**（零第三方依赖，容器内也能跑）：这些是「仓库里那几行」，不解析 Dockerfile
语法——解析会给判据加一层实现与版本差异风险。判据红了说明文件被改坏了，不是环境问题。
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
GATES_DOCKERFILE = REPO_ROOT / "docker" / "sandbox" / "Dockerfile.gates"
BUILD_SCRIPT = REPO_ROOT / "scripts" / "build_sandbox_gates.ps1"
DOCKER_MODULE = REPO_ROOT / "src" / "heagent" / "tools" / "sandbox" / "docker.py"
SANDBOX_DOC = REPO_ROOT / "docs" / "guides" / "sandbox.md"
ENV_EXAMPLE = REPO_ROOT / ".env.example"


def _read(path: Path) -> str:
    assert path.is_file(), f"missing {path.relative_to(REPO_ROOT)}"
    # utf-8-sig：`scripts/*.ps1` 带 BOM（Windows PowerShell 5.1 需要），无 BOM 的文件同样能读。
    return path.read_text(encoding="utf-8-sig")


def _section(text: str, heading_prefix: str) -> str:
    """取以 `heading_prefix` 开头的小节正文（到下一个同级/更高级标题为止）。

    「同一句话出现在别处」不算兑现：覆盖面/判据目录必须落在指定小节里。
    """
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.startswith(heading_prefix)), None)
    assert start is not None, f"missing section {heading_prefix!r}"
    depth = len(heading_prefix) - len(heading_prefix.lstrip("#"))
    body: list[str] = []
    for line in lines[start + 1 :]:
        if line.startswith("#"):
            level = len(line) - len(line.lstrip("#"))
            if level <= depth:
                break
        body.append(line)
    assert body, f"section {heading_prefix!r} is empty"
    return "\n".join(body)


def _docker_module_constant(name: str) -> str:
    """取 `tools/sandbox/docker.py` 的模块级字符串常量（AST 取值，不 import 包）。"""
    tree = ast.parse(_read(DOCKER_MODULE), filename=str(DOCKER_MODULE))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == name:
                    value = ast.literal_eval(node.value)
                    assert isinstance(value, str), f"{name} is not a string literal: {value!r}"
                    return value
    raise AssertionError(f'{DOCKER_MODULE} has no module-level `{name} = "..."`')


def test_gates_image_derives_from_the_runtime_default_image() -> None:
    """`ARG BASE` 默认值 == `docker.py::DEFAULT_IMAGE`：否则建出来的镜像 heagent 不会去用。"""
    text = _read(GATES_DOCKERFILE)
    default_image = _docker_module_constant("DEFAULT_IMAGE")
    match = re.search(r"^ARG BASE=(\S+)$", text, flags=re.MULTILINE)
    assert match is not None, "Dockerfile.gates must declare `ARG BASE=<image>`"
    assert match.group(1) == default_image, (
        f"ARG BASE default {match.group(1)!r} != docker.py DEFAULT_IMAGE {default_image!r}\n"
        "构建脚本建出的 tag 与运行期要起的镜像必须同名，否则换了镜像也没生效"
    )
    assert re.search(r"^FROM \$\{BASE\}$", text, flags=re.MULTILINE), "Dockerfile.gates must derive from ${BASE}"


def test_gates_image_installs_dependencies_only_from_the_lock() -> None:
    """依赖只许从 `requirements.lock` 装——不得在 Dockerfile 里复制版本窗口。"""
    text = _read(GATES_DOCKERFILE)
    install_lines = [line for line in text.splitlines() if "pip install" in line]
    assert install_lines, "Dockerfile.gates must pip install the dev toolchain"
    assert any("requirements.lock" in line for line in install_lines), (
        "Dockerfile.gates must install from requirements.lock (the single dependency truth)"
    )
    specifier = re.compile(r"\b[a-z][a-z0-9_.-]*(?:\[[^\]]*\])?\s*(?:>=|<=|==|~=|<[^<]|>[^>])")
    duplicated = [line for line in install_lines if specifier.search(line)]
    assert not duplicated, "Dockerfile.gates duplicates version windows from pyproject.toml:\n" + "\n".join(
        f"  - {line.strip()}" for line in duplicated
    )


def test_gates_image_does_not_end_up_running_as_root() -> None:
    """最后一条 `USER` 必须是 `sandbox`（与基础镜像、`docker.py` 的 `--user sandbox` 一致）。"""
    users = re.findall(r"^USER\s+(\S+)\s*$", _read(GATES_DOCKERFILE), flags=re.MULTILINE)
    assert users, "Dockerfile.gates must declare USER"
    assert users[-1] == "sandbox", f"Dockerfile.gates ends as USER {users[-1]!r}; expected 'sandbox'"


def test_gates_image_reads_sources_from_the_mounted_workspace() -> None:
    """源码不进镜像：`ENV PYTHONPATH` 必须指向容器内工作目录的 `src`。"""
    text = _read(GATES_DOCKERFILE)
    workdir = _docker_module_constant("CONTAINER_WORKDIR")
    expected = f"ENV PYTHONPATH={workdir}/src"
    assert expected in text, f"Dockerfile.gates must set `{expected}` (sources live in the mounted workspace)"
    # 只看生效行：注释里会**提到**「不做 pip install -e .」，那不是违反。
    directives = [line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    offenders = [line for line in directives if "pip install -e" in line]
    assert not offenders, "Dockerfile.gates must not `pip install -e .` (build context has no sources): " + str(
        offenders
    )


def test_build_script_is_idempotent_and_self_checks() -> None:
    """脚本契约：幂等、`--network=none` 自检两项（工具在镜像里 + 挂载后能 import）、上下文是仓库根。"""
    text = _read(BUILD_SCRIPT)
    assert "[switch]$Force" in text, "build script must expose -Force for rebuilds"
    assert "image inspect $Tag" in text, "build script must check the target image before building (idempotent)"
    assert "--network=none" in text, "self-check must run under --network=none (same posture as runtime)"
    assert "pytest --version" in text and "ruff --version" in text and "mypy --version" in text, (
        "self-check must prove the gate tools are really inside the image"
    )
    # 自检的第二半：挂载工作区后 import 通——只验 `--version` 等于没验 PYTHONPATH/-w 那半边设计。
    assert "import heagent" in text, "self-check must prove `import heagent` works against the mounted workspace"
    assert re.search(r'-v "\$\{root\}:/workspace"', text), (
        "the import self-check must mount the repo root at the container workdir"
    )
    assert re.search(r"-t \$Tag \$root", text), (
        "docker build must use the repo root as build context (needs requirements.lock)"
    )
    assert "SANDBOX_DOCKER_DIGEST" in text, "build script must warn that a digest pin still points at the old image"


def test_image_records_the_lock_digest_so_staleness_cannot_be_silent() -> None:
    """镜像 label 记 lock 摘要、脚本比对它：只查 tag 存在会让「lock 改过、镜像没重建」静默分叉。"""
    dockerfile = _read(GATES_DOCKERFILE)
    assert re.search(r"^ARG LOCK_SHA=", dockerfile, flags=re.MULTILINE), (
        "Dockerfile.gates must accept the lock digest as a build arg"
    )
    assert re.search(r"^LABEL heagent\.requirements\.sha256=\$LOCK_SHA$", dockerfile, flags=re.MULTILINE), (
        "Dockerfile.gates must record the lock digest as a label (the build script reads it back)"
    )
    script = _read(BUILD_SCRIPT)
    assert "Get-FileHash" in script, "build script must hash requirements.lock"
    assert "heagent.requirements.sha256" in script, "build script must read the label back before skipping"
    assert re.search(r'--build-arg "LOCK_SHA=', script), "build script must pass the digest into the build"
    # 摘要不一致必须重建，而不是「tag 在就跳过」。
    assert re.search(r"if \(\$imageHash -eq \$lockHash\)", script), (
        "skip decision must compare the recorded digest, not merely the presence of the tag"
    )


def test_failure_paths_exit_with_distinct_codes() -> None:
    """失败路径必须显式 `exit N`。

    `$ErrorActionPreference='Stop'` 下 `Write-Error` 是**终止性**错误 ⇒ 紧随其后的 `exit N`
    是死代码（所有失败都退 1，「自检失败 2」与「构建失败 1」不可区分，且提示是异常块）。
    """
    text = _read(BUILD_SCRIPT)
    # 只看生效行：注释会**提到** `Write-Error` 的坑，那不是违反。
    directives = [line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    offenders = [line for line in directives if "Write-Error" in line]
    assert not offenders, (
        "build script must not use Write-Error for control flow (it throws under $ErrorActionPreference='Stop', "
        "making the following `exit N` dead code); use the Stop-Gates helper instead: " + str(offenders)
    )
    assert re.search(r"function Stop-Gates", text), "build script must route failures through one helper"
    assert re.search(r"exit \$Code", text), "the failure helper must exit with the requested code"
    assert re.search(r"Stop-Gates '[^']*' 2", text), "self-check failure must exit 2 (distinct from build failure 1)"


def test_docs_and_env_example_hand_over_the_switch() -> None:
    """换镜像的两个落点（文档 + `.env.example`）都要给出键名，否则读者不知道开关在哪。"""
    doc = _read(SANDBOX_DOC)
    section = _section(doc, "## 3.2 ")
    assert "build_sandbox_gates.ps1" in section and "SANDBOX_DOCKER_IMAGE" in section, (
        "§3.2 must name both the build script and the switch key"
    )
    env = _read(ENV_EXAMPLE)
    assert "build_sandbox_gates.ps1" in env, ".env.example must point at the build script"
    assert "heagent-sandbox:3.11-gates" in env, ".env.example must show the gates tag"


def test_windows_powershell_scripts_carry_a_utf8_bom() -> None:
    """`scripts/*.ps1` 必须带 UTF-8 BOM，并把 `param()` 放在第一行。

    两个都是 Windows PowerShell 5.1 的硬口径：① 无 BOM 的 UTF-8 文件被按 ANSI（CP936）解码
    ⇒ 中文提示变乱码；② `param(...)` 必须是脚本的第一个语句 ⇒ 前面不留任何东西（注释其实也允许，
    但一旦解码出错就会变成「意外的标记 )」这种难以归因的 ParserError，所以不留余地）。
    """
    scripts = sorted((REPO_ROOT / "scripts").glob("*.ps1"))
    assert scripts, "scripts/ 下没有 PowerShell 文件（判据空转）"
    missing_bom = [p.name for p in scripts if not p.read_bytes().startswith(b"\xef\xbb\xbf")]
    assert not missing_bom, f"这些 .ps1 缺 UTF-8 BOM（PS 5.1 会按 ANSI 解码成乱码）：{missing_bom}"

    first_code = next(line for line in _read(BUILD_SCRIPT).splitlines() if line.strip())
    assert first_code.strip() == "param(", (
        f"build script must start with `param(` (first non-empty line is {first_code.strip()!r})"
    )


def test_docs_index_the_new_criterion_file() -> None:
    """`docs/guides/sandbox.md` §8 的判据目录必须收录本文件——那张表是判据位置的唯一索引。"""
    index = _section(_read(SANDBOX_DOC), "## 8. ")
    assert "tests/test_sandbox_gates_image.py" in index, (
        "§8 判据位置表漏登 tests/test_sandbox_gates_image.py（新判据必须有索引行）"
    )


def test_scope_claims_match_what_the_image_can_actually_run() -> None:
    """覆盖面 = 镜像里真能跑的门禁：Python 三件 + 文档门（`docs` extra 经 lock 进镜像）。"""
    dockerfile = _read(GATES_DOCKERFILE)
    assert "mkdocstrings" in dockerfile, "Dockerfile.gates must state that the docs gate is covered via the docs extra"
    section = _section(_read(SANDBOX_DOC), "## 3.2 ")
    assert "mkdocstrings" in section, "§3.2 must name the docs gate as covered (docs extra → lock → image)"
    env = _read(ENV_EXAMPLE)
    assert "mkdocs" in env, ".env.example must advertise the docs gate as covered by the gates image"
    script = _read(BUILD_SCRIPT)
    assert "mkdocs --version" in script, "build script self-check must prove mkdocs is inside the image"
