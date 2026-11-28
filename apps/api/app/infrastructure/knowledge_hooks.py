"""Opt-in equivalent of Collector ingestion; legacy node ingestion stays enabled."""

from uuid import UUID

from sqlalchemy import select

from app.agent.hooks import HookContext, HookRegistry
from app.infrastructure.database.knowledge import Evidence, Source
from app.infrastructure.knowledge_store import KnowledgeStore


def register_evidence_ingestion_hook(hooks: HookRegistry, knowledge: KnowledgeStore) -> None:
    async def ingest_collected_evidence(ctx: HookContext) -> None:
        if ctx["node"] != "collector" or ctx["status"] != "completed":
            return
        tenant_id, run_id = UUID(ctx["tenant_id"]), UUID(ctx["run_id"])
        async with knowledge.sessions() as db:
            result = await db.execute(
                select(Evidence, Source)
                .join(
                    Source,
                    (Source.id == Evidence.source_id)
                    & (Source.tenant_id == Evidence.tenant_id)
                    & (Source.run_id == Evidence.run_id),
                )
                .where(
                    Evidence.tenant_id == tenant_id,
                    Evidence.run_id == run_id,
                    Evidence.validity_status == "valid",
                )
                .order_by(Evidence.created_at, Evidence.id)
            )
            rows = result.all()
        for evidence, source in rows:
            scores = evidence.locator_json.get("search_result", {})
            await knowledge.ingest(
                tenant_id,
                evidence.excerpt,
                source_kind="evidence",
                source_ref={
                    "run_id": str(run_id),
                    "evidence_id": str(evidence.id),
                    "url": source.canonical_url,
                    "category": evidence.category,
                    "competitor_name": evidence.locator_json.get("competitor_name"),
                    "origin": source.origin_type,
                    "published_at": scores.get("date"),
                    "rerank_score": scores.get("rerank_score"),
                    "authority": scores.get("authority"),
                },
            )

    hooks.register("after_node", ingest_collected_evidence, name="knowledge_evidence_ingest")
