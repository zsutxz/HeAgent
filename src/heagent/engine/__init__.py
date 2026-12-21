"""运行时引擎（loop engine）公开 API。

本包是 epic 收尾后引入的 P0 运行时治理层（见 ``docs/architecture/engine.md`` 4.12），围绕
:class:`~heagent.agent.loop.AgentLoop` 提供策略门控、工具分发、运行快照、幂等账本与
事件总线，经 :class:`EngineContainer` 注入主循环。此处统一导出对外公开的类型。
"""

from heagent.engine.approval import (
    ApprovalDecision,
    ApprovalHandler,
    ApprovalRequest,
    ConsoleApprovalHandler,
    DenyAllApprovalHandler,
)
from heagent.engine.checkpoint import (
    GoalWorkflowState,
    WorkflowCheckpoint,
    WorkflowCheckpointError,
    WorkflowCheckpointStore,
    WorkflowPhase,
    WorkflowStatus,
)
from heagent.engine.container import EngineContainer
from heagent.engine.context import RunContext, RunStatus
from heagent.engine.executor import ToolExecutor
from heagent.engine.hooks import HookConfig, HookManager, HookResult
from heagent.engine.ledger import ExecutionLedger, ExecutionRecord, ExecutionStatus, LedgerClaim
from heagent.engine.observability import EngineEvent, EventBus, LoggingObserver
from heagent.engine.policy import PolicyEngine, PolicyVerdict, ToolExecutionMode
from heagent.engine.store import RunSnapshot, RunStore
from heagent.engine.workflow_resource import (
    StepApproval,
    StepValidationClauses,
    WorkflowResource,
    WorkflowStepResource,
)
from heagent.engine.workflow_runner import (
    WorkflowGateError,
    WorkflowRunner,
    WorkflowRunnerState,
    WorkflowRunResult,
    WorkflowStepResult,
    required_sections,
)
from heagent.pub.types import StorySpec

__all__ = [
    "ApprovalDecision",
    "ApprovalHandler",
    "ApprovalRequest",
    "ConsoleApprovalHandler",
    "DenyAllApprovalHandler",
    "EngineContainer",
    "EngineEvent",
    "EventBus",
    "ExecutionLedger",
    "HookConfig",
    "HookManager",
    "HookResult",
    "ExecutionRecord",
    "ExecutionStatus",
    "ToolExecutor",
    "LedgerClaim",
    "LoggingObserver",
    "PolicyEngine",
    "PolicyVerdict",
    "ToolExecutionMode",
    "RunContext",
    "RunSnapshot",
    "RunStatus",
    "RunStore",
    "GoalWorkflowState",
    "WorkflowCheckpoint",
    "WorkflowCheckpointError",
    "WorkflowCheckpointStore",
    "WorkflowPhase",
    "WorkflowStatus",
    "WorkflowResource",
    "WorkflowStepResource",
    "StepApproval",
    "StepValidationClauses",
    "StorySpec",
    "required_sections",
    "WorkflowGateError",
    "WorkflowRunResult",
    "WorkflowRunner",
    "WorkflowRunnerState",
    "WorkflowStepResult",
]
