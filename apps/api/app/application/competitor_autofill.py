"""Fill incomplete directory records once, independently of page visits."""

import asyncio
import logging
from contextlib import suppress
from datetime import UTC, datetime
from uuid import uuid5

from pydantic import ValidationError
from sqlalchemy import and_, func, or_, select, update

from app.agent.runtime.contracts import ModelProvider
from app.agent.tools.registry import ToolRegistry
from app.application.auth import TenantContext, identity_view
from app.application.competitor_insights import CompetitorInsightsService
from app.application.competitor_overview import CompetitorOverviewService
from app.domain.competitor_overview import OverviewRequest
from app.domain.errors import DomainError
from app.infrastructure.database.accounts import Tenant, TenantMember, User
from app.infrastructure.database.workspace import CompetitorRecord
from app.infrastructure.providers.chat import ProviderError
from app.infrastructure.resources import Resources

logger = logging.getLogger(__name__)


class CompetitorAutofill:
    def __init__(self, resources: Resources, model: ModelProvider, tools: ToolRegistry):
        self.resources, self.model, self.tools = resources, model, tools
        self.task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self.task = asyncio.create_task(self.run(), name="competitor-autofill")

    async def close(self) -> None:
        if self.task is not None:
            self.task.cancel()
            with suppress(asyncio.CancelledError):
                await self.task

    async def run(self) -> None:
        while True:
            try:
                processed = await self.process_one()
                if not processed:
                    processed = await self.process_insights_one()
            except Exception as exc:
                # This is the background task boundary; never expose provider input or secrets.
                logger.warning("Competitor autofill cycle failed: %s", type(exc).__name__)
                processed = False
            if not processed:
                await asyncio.sleep(2)

    async def process_one(self) -> bool:
        async with self.resources.sessions() as db:
            row = (
                await db.execute(
                    select(CompetitorRecord, User, Tenant, TenantMember)
                    .join(Tenant, Tenant.id == CompetitorRecord.tenant_id)
                    .join(User, User.id == Tenant.created_by)
                    .join(
                        TenantMember,
                        (TenantMember.tenant_id == Tenant.id) & (TenantMember.user_id == User.id),
                    )
                    .where(
                        User.status == "active",
                        TenantMember.status == "active",
                        or_(
                            and_(
                                CompetitorRecord.overview_json["searched_at"].as_string().is_(None),
                                CompetitorRecord.overview_json["autofill_status"]
                                .as_string()
                                .is_(None),
                                or_(
                                    CompetitorRecord.company == "",
                                    CompetitorRecord.country == "",
                                    CompetitorRecord.category == "",
                                    CompetitorRecord.description == "",
                                    CompetitorRecord.website.is_(None),
                                    CompetitorRecord.founded_year.is_(None),
                                ),
                            ),
                            and_(
                                CompetitorRecord.overview_json["findings"] == [],
                                func.jsonb_array_length(CompetitorRecord.overview_json["sources"])
                                > 0,
                                CompetitorRecord.overview_json["autofill_summary_attempted_at"]
                                .as_string()
                                .is_(None),
                                CompetitorRecord.overview_json["autofill_status"]
                                .as_string()
                                .is_distinct_from("running"),
                                CompetitorRecord.overview_json["autofill_status"]
                                .as_string()
                                .is_distinct_from("failed"),
                            ),
                        ),
                    )
                    .order_by(CompetitorRecord.created_at, CompetitorRecord.id)
                    .limit(1)
                    .with_for_update(of=CompetitorRecord, skip_locked=True)
                )
            ).first()
            if row is None:
                return False
            record, user, tenant, member = row
            context = TenantContext(
                session_id=uuid5(tenant.id, "competitor-autofill"),
                csrf_hash="",
                identity=identity_view(user, tenant, member),
            )
            overview = {
                "sources": [],
                "field_sources": {},
                "findings": [],
                **(record.overview_json or {}),
                "autofill_status": "running",
                "autofill_attempted_at": datetime.now(UTC).isoformat(),
                "autofill_summary_attempted_at": datetime.now(UTC).isoformat(),
            }
            # Execution metadata must not invalidate a user's open edit or follow action.
            await db.execute(
                update(CompetitorRecord)
                .where(CompetitorRecord.id == record.id)
                .values(overview_json=overview, updated_at=record.updated_at)
            )
            await db.commit()
            competitor_id, updated_at = record.id, record.updated_at
            reuse_sources = bool(overview["sources"]) and not overview["findings"]
        status = "failed"
        error: str | None = "autofill_interrupted"
        try:
            async with self.resources.sessions() as db:
                await CompetitorOverviewService(db, context, self.model, self.tools).perform(
                    competitor_id,
                    OverviewRequest(expected_updated_at=updated_at),
                    "automatic-summary-v1" if reuse_sources else "automatic-profile-v2",
                    "summarize" if reuse_sources else "enrich",
                    automatic=True,
                )
            status, error = "completed", None
        except DomainError as exc:
            status, error = "failed", exc.code
        finally:
            # Persist even cancellation so a restart cannot silently repeat a paid search.
            async with self.resources.sessions() as db:
                record = await db.scalar(
                    select(CompetitorRecord)
                    .where(
                        CompetitorRecord.id == competitor_id,
                        CompetitorRecord.tenant_id == context.tenant_id,
                    )
                    .with_for_update()
                )
                if record is not None:
                    assert record.overview_json is not None
                    overview = {
                        **record.overview_json,
                        "autofill_status": status,
                        "autofill_error": error,
                    }
                    await db.execute(
                        update(CompetitorRecord)
                        .where(CompetitorRecord.id == record.id)
                        .values(overview_json=overview, updated_at=record.updated_at)
                    )
                    await db.commit()
        return True

    async def process_insights_one(self) -> bool:
        async with self.resources.sessions() as db:
            row = (
                await db.execute(
                    select(CompetitorRecord, User, Tenant, TenantMember)
                    .join(Tenant, Tenant.id == CompetitorRecord.tenant_id)
                    .join(User, User.id == Tenant.created_by)
                    .join(
                        TenantMember,
                        (TenantMember.tenant_id == Tenant.id) & (TenantMember.user_id == User.id),
                    )
                    .where(
                        User.status == "active",
                        TenantMember.status == "active",
                        CompetitorRecord.overview_json["insights_status"].as_string().is_(None),
                        CompetitorRecord.overview_json["insights"]["competitor_name"]
                        .as_string()
                        .is_(None),
                        CompetitorRecord.overview_json["autofill_status"]
                        .as_string()
                        .is_distinct_from("running"),
                    )
                    .order_by(CompetitorRecord.created_at, CompetitorRecord.id)
                    .limit(1)
                    .with_for_update(of=CompetitorRecord, skip_locked=True)
                )
            ).first()
            if row is None:
                return False
            record, user, tenant, member = row
            context = TenantContext(
                session_id=uuid5(tenant.id, "competitor-insights"),
                csrf_hash="",
                identity=identity_view(user, tenant, member),
            )
            overview = {
                "sources": [],
                "field_sources": {},
                "findings": [],
                **(record.overview_json or {}),
                "insights_status": "running",
                "insights_attempted_at": datetime.now(UTC).isoformat(),
            }
            await db.execute(
                update(CompetitorRecord)
                .where(CompetitorRecord.id == record.id)
                .values(overview_json=overview, updated_at=record.updated_at)
            )
            await db.commit()
            competitor_id = record.id
        status, error = "failed", "insights_interrupted"
        errors = []
        try:
            async with self.resources.sessions() as db:
                await CompetitorInsightsService(db, context, self.model, self.tools).fill(
                    competitor_id
                )
            status, error = "completed", ""
        except (DomainError, ProviderError, ValidationError) as exc:
            error = exc.code if isinstance(exc, DomainError) else type(exc).__name__
            if isinstance(exc, ValidationError):
                errors = [
                    {"field": list(issue["loc"]), "type": issue["type"]}
                    for issue in exc.errors(include_input=False, include_context=False)
                ]
        finally:
            # A durable claim prevents refreshes, restarts or other workers repeating a search.
            async with self.resources.sessions() as db:
                record = await db.scalar(
                    select(CompetitorRecord)
                    .where(
                        CompetitorRecord.id == competitor_id,
                        CompetitorRecord.tenant_id == context.tenant_id,
                    )
                    .with_for_update()
                )
                if record is not None:
                    assert record.overview_json is not None
                    await db.execute(
                        update(CompetitorRecord)
                        .where(CompetitorRecord.id == record.id)
                        .values(
                            overview_json={
                                **record.overview_json,
                                "insights_status": status,
                                "insights_error": error,
                                "insights_error_details": errors,
                            },
                            updated_at=record.updated_at,
                        )
                    )
                    await db.commit()
        return True
