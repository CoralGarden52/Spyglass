import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.agent.agents.analysis import AnalysisNodes
from app.agent.agents.collection import CollectionNodes
from app.agent.agents.reporting import ReportingNodes
from app.agent.hooks import ACTIVE_NODE, payload_summary
from app.agent.runtime.context import NodeContext
from app.agent.runtime.state import ResearchState
from app.infrastructure.event_store import ACTIVE_STEP


class StateNode(Protocol):
    async def __call__(self, state: ResearchState) -> ResearchState: ...


def observed(
    context: NodeContext, name: str, node: Callable[[ResearchState], Awaitable[ResearchState]]
) -> StateNode:
    async def execute(state: ResearchState) -> ResearchState:
        step_id = await context.store.events.start_step(name)
        token = ACTIVE_STEP.set(step_id)
        node_token = ACTIVE_NODE.set(name)
        status, refs = "completed", {}
        try:
            await context.emit_hook("before_node", payload=payload_summary(state))
            result = await node(state)
            refs = {
                k: v
                for k, v in result.items()
                if k.endswith("_ref") or k in {"analysis_refs", "report_draft_id", "plan_id"}
            }
            return result
        except asyncio.CancelledError:
            status = "cancelled"
            raise
        except Exception:
            status = "failed"
            raise
        finally:
            ACTIVE_STEP.reset(token)
            try:
                await context.store.events.finish_step(step_id, name, status, refs)
            finally:
                try:
                    await context.emit_hook(
                        "after_node", status=status, payload={"artifact_refs": refs}
                    )
                finally:
                    ACTIVE_NODE.reset(node_token)

    return execute


def route_review(state: ResearchState) -> str:
    review = state.get("review_result") or {}
    return str(review.get("next_target")) if review.get("status") == "repair" else "finish"


def build_graph(
    context: NodeContext, checkpoint: BaseCheckpointSaver[Any], max_repairs: int
) -> CompiledStateGraph[ResearchState, None, ResearchState, ResearchState]:
    collection = CollectionNodes(context)
    analysis = AnalysisNodes(context)
    reporting = ReportingNodes(context, max_repairs)
    market_is_core = context.definitions.get("market_landscape", {}).get("kind") == "core"
    graph = StateGraph(ResearchState)
    for name, node in [
        ("planner", collection.planner),
        ("resolver", collection.resolver),
        ("collector", collection.collector),
        ("normalizer", collection.normalizer),
        ("analyse", analysis.analyse),
        ("product", analysis.product),
        ("pricing", analysis.pricing),
        ("sentiment", analysis.sentiment),
        ("market", analysis.market),
        ("synthesis", analysis.synthesis if market_is_core else analysis.legacy_synthesis),
        ("writer", reporting.writer),
        ("reviewer", reporting.reviewer),
    ]:
        graph.add_node(name, observed(context, name, node))
    graph.add_edge(START, "planner")
    graph.add_conditional_edges(
        "planner",
        lambda state: "greeting" if state.get("assistant_reply") else "research",
        {"greeting": END, "research": "resolver"},
    )
    graph.add_edge("resolver", "collector")
    graph.add_edge("collector", "normalizer")
    graph.add_edge("normalizer", "analyse")
    analyses = ["product", "pricing", "sentiment", "market"]
    if not market_is_core:
        # Preserve the original join channel for pre-S3b frozen checkpoints.
        analyses.remove("market")
    for name in analyses:
        graph.add_edge("analyse", name)
    graph.add_edge(analyses, "synthesis")
    graph.add_edge("synthesis", "writer")
    graph.add_edge("writer", "reviewer")
    graph.add_conditional_edges(
        "reviewer",
        route_review,
        {"collector": "collector", "analyst": "analyse", "writer": "writer", "finish": END},
    )
    return graph.compile(checkpointer=checkpoint)
