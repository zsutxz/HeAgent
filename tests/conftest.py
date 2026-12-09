"""pytest 共享配置。

测试环境关闭运行态产物的保留期回收（日志 / 会话 / 编辑快照 / 沙箱会话目录四个保留期 env 置 0）：
启动入口会跑一次产物回收，而 ``logs/`` 相对 cwd 解析（测试 cwd = 仓库根），不关会去扫/删开发机
真实的 ``logs/``。

运行态存储不需要开关保护，分两处密封到 tmp：数据根里的（ledger / sessions 等）由 autouse 夹具
``_seal_heagent_home`` 经 ``HEAGENT_HOME`` 密封；项目声明区的 runs / cron / memory 由 ``_seal_repo_runtime_state``
密封（pytest 的 cwd 就是仓库根，这三项的缺省落点因此是开发机的真实数据）。ledger / run 清理、陈旧 running
收尾与清理节流在测试里照常按生产默认值运行。

测试经 env 关闭，穿越 ``reset_settings()``（env 持久，单例重载仍读到 0）。直接测清理的用例
手动覆盖对应的保留期参数或 ``monkeypatch.setenv``，不受此影响。
"""

from __future__ import annotations

import os
import shutil
import uuid
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

from heagent.config import Settings, reset_settings
from heagent.pub.workspace import WorkspacePaths
from heagent.tools.registry import ToolRegistry

# 必须在 heagent.config 首次 import / get_settings() 之前设置（pydantic-settings 懒加载）。
# setdefault 不覆盖用户已在环境/.env 中显式设置的值。
# 运行时产物保留期（日志 / 会话 / 编辑快照 / 沙箱会话目录）关掉：测试会真的调 CLI 入口，
# 不关的话会去扫/删仓库根下真实的 logs/（它相对 cwd 解析）。
os.environ.setdefault("LOG_RETENTION_DAYS", "0")
os.environ.setdefault("SESSION_RETENTION_DAYS", "0")
os.environ.setdefault("EDIT_SNAPSHOT_RETENTION_DAYS", "0")
os.environ.setdefault("SANDBOX_DIR_RETENTION_DAYS", "0")


# ── 默认 CLI 的内嵌 HTTP 服务（Epic 49 Story 49-2） ──
#
# Story 49-2 起，默认 CLI（`heagent` / `heagent "prompt"` / `heagent run ...`）会在**同一个
# asyncio 生命周期**里启动 HTTP 服务。若每个走 CLI 的测试都真的绑定端口，测试之间会互相抢端口、
# 明显变慢，还会被防火墙与执行顺序放大成 flaky。故此处**默认把构造替换成轻量替身**：只记录调用，
# 不绑定、不导入 ASGI 栈。
#
# 真实实现（绑定、就绪门禁、有界关闭、serve 循环 failure 传播、端口释放）由
# `tests/test_cli_http_lifecycle.py` 覆盖——那里的用例加 `@pytest.mark.embedded_http_service`
# 退出本替身，并使用随机空闲端口。

_EMBEDDED_HTTP_SERVICES: list[_StubEmbeddedHttp] = []


class _StubEmbeddedHttp:
    """默认 CLI 内嵌 HTTP 服务的替身：只记录生命周期，不绑定端口、不起 ASGI 栈。"""

    def __init__(self) -> None:
        self.address = "127.0.0.1:0"
        self.failure: BaseException | None = None
        self.started = False
        self.closed = False
        # 与真实服务同形的中枢属性（Epic 58）：替身没有 listener ⇒ 两个中枢都缺席。
        self.cli_hub: object | None = None
        self.notification_hub: object | None = None

    async def start(self) -> None:
        self.started = True

    async def close(self, *, drain_auto_resume: bool = True) -> None:
        """与生产面同签名；替身无后台续跑任务，``drain_auto_resume`` 无事可做。"""
        del drain_auto_resume
        self.closed = True

    async def __aenter__(self) -> _StubEmbeddedHttp:
        await self.start()
        return self

    async def __aexit__(self, exc_type: object, exc: object, traceback: object) -> None:
        await self.close()


@pytest.fixture(autouse=True)
def _stub_embedded_http_service(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """把默认 CLI 的内嵌 HTTP 服务替换成替身（理由见上方注释）。"""
    _EMBEDDED_HTTP_SERVICES.clear()
    if "embedded_http_service" in request.keywords:
        return

    from heagent.cli import http as cli_http

    def _build(_settings: object, **_kwargs: object) -> _StubEmbeddedHttp:
        service = _StubEmbeddedHttp()
        _EMBEDDED_HTTP_SERVICES.append(service)
        return service

    monkeypatch.setattr(cli_http, "build_http_service", _build)


@pytest.fixture()
def embedded_http_services() -> list[_StubEmbeddedHttp]:
    """本次测试里被构造的替身服务（真实模式下为空——真实构造不经过替身工厂）。"""
    return _EMBEDDED_HTTP_SERVICES


@pytest.fixture()
def stub_web_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    """把 ``web_fetch`` 的 DNS 解析换成固定公网地址，避免真实 DNS。

    默认所有主机解析为 ``93.184.216.34``（example.com 的真实公网地址）。**不能用 TEST-NET**
    （``203.0.113.x`` / ``192.0.2.x``）：Python ``ipaddress`` 把那些判为 ``is_private``，
    SSRF 白名单会拦。需要非公网解析结果的用例在测试体内再 monkeypatch
    ``heagent.tools.builtins.web._resolve_addresses`` 覆盖本夹具。

    非 autouse：``tests/test_web_fetch.py`` 用模块级 autouse 的 ``_stub_dns`` 包一层复用本夹具；
    借用它的 ``_make_mock``（MockTransport）的其它模块（如 ``tests/test_epic35.py``）按需显式声明
    ——否则用例会走真实解析，在无网环境（容器 ``--network=none``）里红成 DNS 失败。
    """

    async def _public(host: str) -> list[str]:
        return ["93.184.216.34"]

    monkeypatch.setattr("heagent.tools.builtins.web._resolve_addresses", _public)


@pytest.fixture(autouse=True)
def _isolate_dotenv_files(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    """隔离用户层（``~/.heagent/setting.md``）与项目层（``.env``）两层配置加载。

    ``Settings.model_config.env_file``（项目层）在模块导入时固化为 ``[".env"]``，
    ``monkeypatch.chdir`` 对其无效；用户层路径是 ``Settings._user_setting_file`` ClassVar。
    若开发者本机存在 ``~/.heagent/setting.md``（迁移产物）或项目根 ``.env``（真实 key /
    ``MAX_ITERATIONS`` 等），不带 ``_env_file`` 的 ``Settings()`` 会读到真实配置，使断言默认值
    的用例本地失败而 CI（无配置文件）通过——不可复现。两层都指向 tmp 下不存在的文件即可；
    显式传 ``_env_file`` 或经 ``with_user_setting_layer`` 注入的用例不受影响。用户层密封同时
    密封了迁移锚点（``_legacy_env_file`` 一并指向 tmp）——若漏掉，源取值会拿真实
    ``~/.heagent/.env`` 当 legacy，把开发机配置迁移掉。测试永不碰本机真实 ``~/.heagent``。
    返回改动前的原始 env_file 序列，供源码契约类测试断言。
    """
    source_env_files = list(Settings.model_config["env_file"])
    monkeypatch.setitem(Settings.model_config, "env_file", [str(tmp_path / "nonexistent_project.env")])
    monkeypatch.setattr(Settings, "_user_setting_file", tmp_path / "nonexistent_setting.md")
    # 密封迁移锚点：若只密封 md 路径，源取值时会拿真实 ~/.heagent/.env 当 legacy——把开发机
    # 配置迁移掉。两个锚点必须一起密封。
    monkeypatch.setattr(Settings, "_legacy_env_file", tmp_path / "nonexistent_legacy.env")
    # 隔离单例状态：每个测试从干净 Settings 开始（跨测试 env 泄漏如
    # GOAL_CHECKPOINT_MODE=auto 会污染后续断言默认值的用例）。
    reset_settings()
    return source_env_files


@pytest.fixture(autouse=True)
def _seal_global_skill_roots(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """密封双根技能库的全局根：指向 tmp 下不存在的目录，不碰用户真实 ``~/.heagent/skills``。

    ``default_skill_roots``（4 个装配点与 goal 的 ``resolve_skill_package``）经
    ``heagent.skills.skill_store.GLOBAL_CONFIG_DIR`` 取全局锚点——开发者本机若在全局根
    放了同名技能（如 he-goal），goal 测试会解析到它并显性报 revision 漂移，CI（无全局根）
    通过——不可复现。只 patch skill_store 命名空间内的绑定，不动 ``heagent.config`` 本体
    （全局 .env 等其他消费方由 :func:`_isolate_dotenv_files` 另行密封）。
    """
    import heagent.skills.skill_store as skill_store_module

    monkeypatch.setattr(skill_store_module, "GLOBAL_CONFIG_DIR", tmp_path / "sealed-global-home" / ".heagent")


@pytest.fixture(autouse=True)
def _seal_heagent_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """密封家根：``HEAGENT_HOME`` → tmp，并把 **import 期固化**的 ``GLOBAL_*`` 符号逐处指过去。

    不密封则任何经引擎 / 控制台的测试都会把 runs / sessions / backups / audit 写进本机真实
    ``~/.heagent/projects/<slug>/``。

    运行态迁用户目录后，``WorkspacePaths.data_root`` 的缺省是 ``heagent_home()``——它**每次调用**
    读 env，密封即时生效、不用重建对象。

    ``config.GLOBAL_CONFIG_DIR`` / ``GLOBAL_SETTING_FILE`` / ``LEGACY_GLOBAL_ENV_FILE`` 是 import 期
    常量（``heagent_home()`` 在那时求值），env 密封改不到它们；而 ``cli/init`` / ``cli/interactive``
    是把它们 import 成模块符号用的——``heagent init`` 会 ``mkdir`` 真实 ``~/.heagent``，交互式 REPL
    会读写真实 ``~/.heagent/history``（``atexit`` 回写）⇒ 逐模块 ``monkeypatch.setattr``，否则
    「测试永不碰本机真实 ``~/.heagent``」只是句愿望。技能全局根另有
    :func:`_seal_global_skill_roots`（替换的是 ``skill_store`` 那份符号），用户层 ``setting.md`` 与
    项目 ``.env`` 由 :func:`_isolate_dotenv_files` 密封。
    """
    home = tmp_path / "heagent-home"
    monkeypatch.setenv("HEAGENT_HOME", str(home))
    from heagent.cli import init as cli_init  # noqa: PLC0415 - 延迟导入：避免拉重 CLI 栈
    from heagent.cli import interactive as cli_interactive  # noqa: PLC0415

    for module in (cli_init, cli_interactive):
        # 逐名 setattr：两个模块 import 的名字集不同（interactive 只用 GLOBAL_CONFIG_DIR）。
        for name, target in (
            ("GLOBAL_CONFIG_DIR", home),
            ("GLOBAL_SETTING_FILE", home / "setting.md"),
            ("LEGACY_GLOBAL_ENV_FILE", home / ".env"),
        ):
            if hasattr(module, name):
                monkeypatch.setattr(module, name, target)


#: 开发机的活数据锚点：仓库根的 ``.heagent/{runs,cron,memory}`` 就是真实的 run 快照 / 定时任务 / 长期记忆。
_REPO_ROOT = Path(__file__).resolve().parents[1]


def _seal_state_property(original: property, sealed_root: Path) -> property:
    """包一层 ``WorkspacePaths`` 属性：工作区根恰是仓库根时，按 ``sealed_root`` 取同一属性的值。

    值仍由**原属性**在影子工作区上算出（``model_copy`` 只换 ``root``）——相对布局不在 conftest 里复述。
    """

    @property
    def sealed(self: WorkspacePaths) -> Path:
        if self.root != _REPO_ROOT:
            return original.fget(self)
        return original.fget(self.model_copy(update={"root": sealed_root}))

    return sealed


@pytest.fixture(autouse=True)
def _seal_repo_runtime_state(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """密封仓库根的 ``.heagent/{runs,cron,memory}``：以仓库根为工作区的缺省落点一律改落 tmp。

    为什么必须有：runs / cron / memory 落项目声明区后，任何以 cwd（= 仓库根）取缺省落点的用例都会直接读写
    开发机真实的 run 快照 / 定时任务 / 长期记忆。项目声明区没有 env 缝（数据根有 ``HEAGENT_HOME``），
    所以在属性上包一层。只认「仓库根本身」：显式传 tmp 工作区的用例走真实布局，布局由
    ``tests/test_workspace_paths.py`` 钉住（含本夹具的契约）。进程内 monkeypatch 管不到子进程——子进程形态
    的泄漏靠「全量跑完这三个目录清单零变化」兜底。
    """
    sealed_root = tmp_path / "sealed-repo"
    for name in ("runs", "cron_file", "memory_file"):
        monkeypatch.setattr(WorkspacePaths, name, _seal_state_property(getattr(WorkspacePaths, name), sealed_root))


@pytest.fixture(autouse=True)
def _seal_credential_env_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    """密封凭据类 OS 环境变量：pydantic-settings 直读进程环境，文件层密封（``_isolate_dotenv_files``）挡不住这一层。

    开发机常设 DEEPSEEK/KIMI 等凭据键 ⇒ 「未配置凭据」假设的用例（向导跳过提问 / doctor
    ``no_credentials`` 不报 / 配置验证不拦）本机恒红而 CI 通过——不可复现，与文件层密封同一立场。
    键集取 wizard 的 SECRET 面（唯一权威），另补三个 wizard 不问但配置加载会认的键。
    """
    from heagent.cli.wizard import WIZARD_ITEMS, WizardKind

    keys = {item.key for item in WIZARD_ITEMS if item.kind is WizardKind.SECRET}
    keys |= {"OPENAI_API_KEY", "ANTHROPIC_API_KEYS", "ANTHROPIC_AUTH_TOKEN"}
    for key in keys:
        monkeypatch.delenv(key, raising=False)


@pytest.fixture(autouse=True)
def _reset_token_calibration() -> None:
    """隔离 token 校准的进程级全局状态（``tokens._CALIBRATION``）。

    校准读侧接线（2026-11-12 审查修复）后，携带 usage 的 stub 样本会真实落键
    （如 ``stub``），后续按模型键读侧的用例会被前面用例留下的系数污染——
    窗口重置/压缩判定随之漂移。与 :func:`_isolate_dotenv_files` 隔离 Settings
    单例同一立场：模块级可变状态在用例间必须归零。
    """
    from heagent.context.tokens import _CALIBRATION

    _CALIBRATION.clear()
    yield
    _CALIBRATION.clear()


@pytest.fixture()
def goal_workflow_root(tmp_path: Path) -> Path:
    """在 tmp_path 下搭 ``he-goal`` 技能包骨架，模板复用仓库随包发布的真实文件。

    模板是 /goal 的硬性运行时依赖且 CLI 无内置兜底——此前两个 goal 测试文件各持一份
    copytree 副本，provisioning 规则变化时极易只改一处（此处收敛为唯一定义）。
    调用方 fixture 自行写入各自的 ``workflow.md`` 内容后 chdir 使用。
    """
    root = tmp_path / ".heagent" / "skills" / "he-goal"
    root.mkdir(parents=True)
    (root / "SKILL.md").write_text(
        "---\nname: he-goal\ndescription: test package\n---\n\n# test package\n",
        encoding="utf-8",
    )
    (root / "meta.yaml").write_text("canonical_id: he-goal\n", encoding="utf-8")
    shutil.copytree(
        Path(__file__).resolve().parents[1] / ".heagent" / "skills" / "he-goal" / "templates",
        root / "templates",
    )
    return root


# ── 跨文件收敛的可复用 fixture（重复定义收口到唯一定义）────────────────────


@pytest.fixture()
def clean_settings() -> Iterator[None]:
    """Settings 单例前后归零（散布多个测试文件的同一份定义收敛至此）。"""
    reset_settings()
    yield
    reset_settings()


@pytest.fixture()
def workspace_dir() -> Path:
    """``.test-workdirs`` 下的独立工作目录，用后清理。"""
    base = Path.cwd() / ".test-workdirs"
    path = base / f"ws-{uuid.uuid4().hex[:8]}"
    path.mkdir(parents=True, exist_ok=True)
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


@pytest.fixture()
def fresh_registry() -> ToolRegistry:
    """非单例的新 registry（文件内隔离，不污染全局注册表）。"""
    return ToolRegistry()


@pytest.fixture()
def successful_step(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """步骤执行缝的替身：成功输出，记录每次 prompt（goal 族测试共用）。"""
    calls: list[str] = []

    async def run_step(provider: object, engine: object, prompt: str, **kwargs: object) -> SimpleNamespace:
        calls.append(prompt)
        return SimpleNamespace(success=True, output=f"output-{len(calls)}")

    monkeypatch.setattr("heagent.cli.goal.execution._goal_session", run_step)
    return calls


@pytest.fixture(autouse=True)
def _reset_auto_resume_attempts() -> Iterator[None]:
    """自动续跑的「本进程已续集合」是模块级状态（E80）：逐例前后清空，避免跨用例串味。

    生产里它天然随进程启动为空（``AUTO_RESUME_MAX_PER_PROCESS`` 也只按进程计数），但测试
    进程会跑上千条用例，不清会让「另一个用例续跑过 r1」变成假失败。
    """
    from heagent.agent.auto_resume import reset_auto_resume_state

    reset_auto_resume_state()
    yield
    reset_auto_resume_state()


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item: pytest.Item, nextitem: pytest.Item | None) -> object:  # noqa: ARG001
    """收尾守卫：用例结束后仍有没跑完的自动续跑后台任务 ⇒ 在这条用例上报错（泄漏不被静默抹掉）。

    放在钩子而不是夹具里：事件循环夹具的收尾会把残留任务静默取消，轮到夹具收尾时任务已经
    ``done()``，查不出 pending。这里在夹具定案**之前**取证、之后才报错——报错若在 ``yield`` 前
    抛出，夹具收尾就不会再跑。清空集合同理：不清会让上一例的 task 计入下一例的「容器级持有」断言。
    """
    from heagent.agent.run_lifecycle import _AUTO_RESUME_TASKS

    leaked = [task for task in _AUTO_RESUME_TASKS if not task.done()]
    _AUTO_RESUME_TASKS.clear()
    outcome = yield
    assert not leaked, f"用例泄漏了未完成的后台任务：{leaked}"
    return outcome


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    """``tests/fixtures/`` 解析根（测试数据集中宿；契约见 ``tests/test_fixtures_contract.py``）。

    经 ``__file__`` 锚定，与启动 CWD 无关；模块级常量无法注入 fixture 时，用同款
    ``Path(__file__)`` 锚定（惯例见 ``tests/fixtures/README.md``）。
    """
    return Path(__file__).resolve().parent / "fixtures"
