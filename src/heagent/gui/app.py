"""Textual App — root application shell.

持有 AgentLoop / AgentBridge / GuiState + 全部 Stores + 事件观察者，管理多页面导航。

BridgeMessage 路由：
    AgentBridge.post() → App（本层）→ 当前活动 Screen → ChatScreen 或其他 Screen 各自处理。
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any, ClassVar

from textual.app import App, ComposeResult
from textual.widgets import Footer

from heagent.gui.screens.chat import ChatScreen

if TYPE_CHECKING:
    from textual.screen import Screen

    from heagent.agent.loop import AgentLoop
    from heagent.cron.jobs import JobStore
    from heagent.cron.scheduler import CronScheduler
    from heagent.engine import EngineContainer
    from heagent.gui.bridge import AgentBridge, BridgeMessage
    from heagent.gui.observers import GuiEventObserver
    from heagent.gui.state import GuiState
    from heagent.memory.facts import FactStore
    from heagent.memory.profile import ProfileStore
    from heagent.skills import SkillStore


logger = logging.getLogger(__name__)


async def _drain_auto_resume_tasks() -> int:
    """退出前取消并收尾后台自动续跑任务（A82② / R4 的 GUI 退出面）；**关停路径 fail-safe**：异常只记 WARNING，不外抛。

    为什么需要：``heagent gui`` 是第三个会派生后台续跑任务的进程入口（``AgentLoop.run_stream()``
    与 CLI 一样经 ``init_new_run`` → ``_schedule_auto_resume`` 投递），而它既不经过
    ``EmbeddedHttpService.close()`` 也不经过 ``_serve_web`` ⇒ 不做这一步，任务会随事件循环关闭被
    硬杀在 ``resume()`` 中途（盘上留下半截续跑痕迹）。注意「下一进程会再续一遍同一 run」不成立：
    ``close_stale_running`` 只收 RUNNING 快照，而留下的标记 / 重放起点会让后续判据落 ``already_resumed``。

    为什么延迟导入：本模块属入口层，``run_lifecycle`` 会拉进整个运行栈；只有真发生退出时才需要它。
    延迟导入同时是测试缝：模块级 ``from … import`` 会把名字绑死在导入时刻，对
    ``heagent.agent.run_lifecycle.drain_auto_resume_tasks`` 打的桩就看不见。

    有界预算不在这里另设：唯一真源是 ``run_lifecycle.drain_auto_resume_tasks`` 的默认
    ``timeout``（把「取消后台协程」与 listener 的 ``shutdown_timeout``（排空在途 run）绑在同一个数上，
    会让两边互相顶）。

    **这是与 ``cli/http.py::_drain_auto_resume_tasks`` 的刻意重复，不是漏提取**：抽公共模块要么让
    ``gui`` 与 ``cli`` 两个入口层横向互相依赖，要么把关停语义下沉进 ``agent`` 层；十来行重复比新增
    一条跨入口依赖便宜得多。两份包装（``cli/http.py`` 一份 + 本模块一份）的**语义**必须逐字一致。
    """
    try:
        from heagent.agent.run_lifecycle import drain_auto_resume_tasks  # noqa: PLC0415

        return await drain_auto_resume_tasks()
    except asyncio.CancelledError:
        # 退出本身被打断：照既有约定原样传播（关停路径上别的 await 也是这么处理的）。
        raise
    except Exception as exc:
        # 退出期把异常抛给调用方，等于把「正常退出」变成「退出时报错」，而此刻能做的只有记录。
        logger.warning("auto-resume drain at GUI exit failed (%s: %s)", type(exc).__name__, exc)
        return 0


class HeAgentApp(App[None]):
    """HeAgent terminal UI application. F1-F6 导航到各管理页面。"""

    TITLE = "HeAgent"
    SUB_TITLE = "A self-improving AI Agent"

    # Textual 1.0 无 get_current_app() API（2.x 才有），自行实现。
    _current_app: ClassVar[HeAgentApp | None] = None

    BINDINGS = [
        ("f1", "switch_to_chat", "聊天"),
        ("f2", "switch_to_skills", "技能"),
        ("f3", "switch_to_cron", "Cron"),
        ("f4", "switch_to_memory", "记忆"),
        ("f5", "switch_to_runs", "运行"),
        ("f6", "switch_to_logs", "日志"),
        ("ctrl+q", "quit", "退出"),
    ]

    def __init__(
        self,
        bridge: AgentBridge,
        state: GuiState,
        *,
        loop: AgentLoop | None = None,
        skill_store: SkillStore | None = None,
        job_store: JobStore | None = None,
        fact_store: FactStore | None = None,
        profile_store: ProfileStore | None = None,
        cron_scheduler: CronScheduler | None = None,
        event_observer: GuiEventObserver | None = None,
    ) -> None:
        super().__init__()
        self._bridge = bridge
        self._state = state
        # 命名为 _agent_loop 避免与 Textual App._loop（asyncio 事件循环）冲突
        self._agent_loop = loop
        self.skill_store = skill_store
        self.job_store = job_store
        self.fact_store = fact_store
        self.profile_store = profile_store
        # cron 调度器（`/goal auto` 已移除；遗留 goal-advance job 由 runner 收尸）由 GUI 会话驱动。
        self.cron_scheduler = cron_scheduler
        # 事件观察者引用（供 EventLog widget 拉取），经构造参数注入。
        self._event_observer = event_observer
        # 注册当前实例 + 回注给 bridge（Textual 1.0 无 get_current_app API）
        HeAgentApp._current_app = self
        bridge.set_app(self)

    @classmethod
    def get_current_app(cls) -> HeAgentApp | None:
        """返回当前 HeAgentApp 单例（模拟 Textual 2.x API）。"""
        return cls._current_app

    @property
    def engine(self) -> EngineContainer | None:
        """EngineContainer，供 RunsScreen 访问 RunStore。"""
        if self._agent_loop:
            return self._agent_loop.engine
        return None

    @property
    def agent_loop(self) -> AgentLoop | None:
        """AgentLoop 实例，供外部 Screen/widget 访问。"""
        return self._agent_loop

    async def on_mount(self) -> None:
        """启动时压入主聊天屏；若已配置则启动 cron 调度器。"""
        self.push_screen(ChatScreen(self._bridge, self._state))
        if self.cron_scheduler is not None:
            await self.cron_scheduler.start()

    def compose(self) -> ComposeResult:
        yield Footer()

    # ── BridgeMessage 路由 ─────────────────────────────────
    # AgentBridge.post() 把 BridgeMessage 投到 App 根节点；
    # Textual 消息只沿 DOM 树向上冒泡，不会向下传播。
    # 因此我们在 App 层拦截，再转发给当前活动 Screen。

    def on_bridge_message(self, message: BridgeMessage) -> None:
        """拦截 BridgeMessage 并转发给当前活动 Screen。"""
        screen = self.screen
        if isinstance(screen, ChatScreen):
            screen.on_bridge_message(message)

    # ── 导航动作 ───────────────────────────────────────────

    def action_switch_to_chat(self) -> None:
        self._switch_or_push(ChatScreen(self._bridge, self._state))

    def action_switch_to_skills(self) -> None:
        from heagent.gui.screens.skills import SkillScreen

        self._switch_or_push(SkillScreen(self.skill_store))

    def action_switch_to_cron(self) -> None:
        from heagent.gui.screens.cron import CronScreen

        self._switch_or_push(CronScreen(self.job_store))

    def action_switch_to_memory(self) -> None:
        from heagent.gui.screens.memory import MemoryScreen

        self._switch_or_push(MemoryScreen(self.fact_store, self.profile_store))

    def action_switch_to_runs(self) -> None:
        from heagent.gui.screens.runs import RunsScreen

        self._switch_or_push(RunsScreen(self.engine))

    def action_switch_to_logs(self) -> None:
        from heagent.gui.screens.event_log import EventLogScreen

        self._switch_or_push(EventLogScreen())

    def _switch_or_push(self, screen: Screen[Any]) -> None:
        """若目标 Screen 已在栈中 → pop 回到它；否则 push 新实例。"""
        for s in self._screen_stack:
            if type(s) is type(screen):
                while self.screen is not s:
                    self.pop_screen()
                return
        self.push_screen(screen)

    async def action_quit(self) -> None:
        """退出：先中断 Agent、停 cron 调度器、drain 后台续跑任务，再交给 Textual 退出。

        drain 必须在 ``super().action_quit()``（= ``self.exit()`` → 投递 ``ExitApp`` → 消息循环
        收尾 → ``_shutdown()``）**之前**：一旦走到 ``_shutdown()``，退出已经在收尾，此刻再 cancel
        后台任务是「在别人已经开始拆房子时搬家具」。顺序：``bridge.cancel()`` → cron 停下（不再派生
        新任务）→ drain（把已有任务收成确定点）。

        覆盖面：``ctrl+q`` 是**本类自己的** binding（``("ctrl+q", "quit", "退出")``）；``ctrl+c`` 在 Textual 1.0
        基类里绑的是 ``help_quit``（显示「按 ctrl+q 退出」的提示屏），并不直接到本动作。不经
        ``action_quit`` 的退出（``app.exit()``、外部 ``app.run_test()`` 收尾）由 :meth:`on_unmount` 兜底。
        """
        self._bridge.cancel()
        if self.cron_scheduler is not None:
            await self.cron_scheduler.stop()
        await _drain_auto_resume_tasks()
        await super().action_quit()

    async def on_unmount(self) -> None:
        """兜底 drain（A82②）：覆盖不走 :meth:`action_quit` 的退出路径。

        Textual 1.0 的退出收尾 ``App._shutdown()`` 会 ``await self._dispatch_message(events.Unmount())``
        ——handler 是被 **await** 的（不是 fire-and-forget），因此 ``app.exit()`` 直接退出、
        ``run_test()`` 上下文收尾这类路径同样在这里拿到一次 drain 机会。实测证据见
        ``tests/test_gui_auto_resume_drain.py`` 的 ``test_exit_without_action_quit_still_drains``。

        幂等：``action_quit()`` 已 drain 过时集合为空 ⇒ ``run_lifecycle.drain_auto_resume_tasks``
        立即返回 0（不建协程、不 await、不打日志），所以两处都挂不产生第二次副作用。

        **覆盖不到的退出方式**：``SIGKILL`` / 进程被外部硬杀 / driver（终端驱动）崩溃 / 事件循环本身
        被 ``loop.close()`` —— 这些路径上 Python 拿不到任何回调，快照只能留给下一进程的 sweep 收尾
        （这正是 R4「进程退出前显式 cancel」与「跨进程 claim」互补、而非互相替代的原因）。
        """
        await _drain_auto_resume_tasks()
