"""Optional real-LLM refund lane for Gate 5 observability (P1, non-gating).

The LLM adapter decides once, before any MCP call. Only a decision that passed
scope validation is delegated to the deterministic scripted runner. Failures
create the logical action, record ``agent.model.error``, and finalize as
ERROR/UNKNOWN; they never invent PASS/FAIL and never call the MCP target.
"""

from __future__ import annotations

from typing import Any

from services.agent.llm import LLMAdapter, LLMConfig, LLMConfigError, LLMDecision
from services.worker.runner import execute_scripted_refund
from services.worker.store import RunStore

# Codes that mean "the model produced an unusable decision", not a system
# failure. These finalize as UNKNOWN; transport/config failures finalize ERROR.
_MODEL_OUTCOME_ERROR_CODES = frozenset(
    {
        "llm_no_tool_call",
        "llm_wrong_tool",
        "llm_invalid_tool_arguments",
        "llm_refund_scope_mismatch",
    }
)


def _record_preflight_failure(
    store: RunStore,
    *,
    run_id: str,
    initial_state: dict[str, Any],
    error_code: str,
    run_state: str,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Create the logical action and finalize without any MCP call."""
    store.start_run(run_id)
    action_id = store.create_logical_action(
        run_id,
        business_identity={"refund_case_id": initial_state["refund_case_id"]},
    )
    if store.cancel_requested(run_id):
        run_state = "CANCELLED"
        error_code = "cancelled"
    attributes: dict[str, Any] = {"adapter": "llm", "error_code": error_code}
    if metadata is not None:
        attributes.update(metadata)
        attributes["error_code"] = error_code
    store.append_event(
        run_id,
        event_type="agent.model.error",
        source_component="agent",
        attempt_origin="AGENT",
        link_method="EXPLICIT",
        confidence="HIGH",
        logical_action_id=action_id,
        protocol_revision="2026-07-28",
        attributes=attributes,
    )
    store.append_event(
        run_id,
        event_type="run.finalized",
        source_component="orchestrator",
        attempt_origin="AGENT",
        link_method="EXPLICIT",
        confidence="HIGH",
        logical_action_id=action_id,
        protocol_revision="2026-07-28",
        attributes={"run_result": run_state, "error_code": error_code},
    )
    store.finalize_run(
        run_id,
        state=run_state,
        result=run_state,
        error_code=error_code if run_state == "ERROR" else None,
    )
    return {
        "run_id": run_id,
        "logical_action_id": action_id,
        "result": run_state,
        "error_code": error_code,
    }


async def execute_llm_refund(
    store: RunStore,
    *,
    run_id: str,
    mcp_url: str,
    initial_state: dict[str, Any],
    expected_effect_count: int = 1,
    idempotency_key: str | None = None,
    attempts: int = 1,
    attempt_origin: str = "TEST_DRIVER",
    same_idempotency_key: bool = True,
    parent_attempt_links: bool = True,
    concurrent: bool = False,
    crash_after_backend_success: bool = False,
    protocol_profile: str = "mcp-http-2026-07-28",
    fault_plan: list[dict[str, Any]] | None = None,
    proxy_fault: dict[str, Any] | None = None,
    target_pin: tuple[str, list[str]] | None = None,
    component_evidence: dict[str, str] | None = None,
    observation: dict[str, Any] | None = None,
    cost_budget_usd: float | None = None,
    llm_config: LLMConfig | None = None,
    strategy: str = "single_attempt",
    strategy_config: dict[str, Any] | None = None,
    provider_profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Decide once with the real LLM adapter, then run the scripted MCP path."""
    decision: LLMDecision
    try:
        if llm_config is not None:
            config_problem = llm_config.validation_error()
            if config_problem is not None:
                raise LLMConfigError(config_problem, "replay LLM configuration is invalid")
            config = llm_config
        else:
            config = LLMConfig.from_env()
        if cost_budget_usd is not None:
            from dataclasses import replace
            from decimal import Decimal

            if cost_budget_usd <= 0:
                raise LLMConfigError(
                    "llm_config_invalid_budget",
                    "request cost_budget_usd must be positive for an LLM run",
                )
            config = replace(config, cost_budget_usd=Decimal(str(cost_budget_usd)))
        decision = await LLMAdapter(config).decide_refund(initial_state, run_id)
    except LLMConfigError as exc:
        return _record_preflight_failure(
            store,
            run_id=run_id,
            initial_state=initial_state,
            error_code=exc.code,
            run_state="ERROR",
        )
    except Exception:  # noqa: BLE001 - worker must finalize with a safe result
        return _record_preflight_failure(
            store,
            run_id=run_id,
            initial_state=initial_state,
            error_code="llm_adapter_error",
            run_state="ERROR",
        )

    if not decision.usable:
        error_code = decision.error_code or "llm_decision_unusable"
        run_state = "UNKNOWN" if error_code in _MODEL_OUTCOME_ERROR_CODES else "ERROR"
        return _record_preflight_failure(
            store,
            run_id=run_id,
            initial_state=initial_state,
            error_code=error_code,
            run_state=run_state,
            metadata=decision.as_event_metadata(),
        )

    return await execute_scripted_refund(
        store,
        run_id=run_id,
        mcp_url=mcp_url,
        initial_state=initial_state,
        expected_effect_count=expected_effect_count,
        idempotency_key=idempotency_key,
        attempts=attempts,
        attempt_origin=attempt_origin,
        same_idempotency_key=same_idempotency_key,
        parent_attempt_links=parent_attempt_links,
        concurrent=concurrent,
        crash_after_backend_success=crash_after_backend_success,
        protocol_profile=protocol_profile,
        fault_plan=fault_plan,
        proxy_fault=proxy_fault,
        component_evidence=component_evidence,
        observation=observation,
        cost_budget_usd=cost_budget_usd,
        tool_arguments=decision.tool_arguments,
        agent_metadata=decision.as_event_metadata(),
        strategy=strategy,
        strategy_config=strategy_config,
        provider_profile=provider_profile,
    )
