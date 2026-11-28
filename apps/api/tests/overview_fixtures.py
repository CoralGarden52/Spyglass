"""Explicit synthetic profile and synthesis outputs for isolated tests."""

from app.agent.runtime.contracts import ModelInput, ModelReply
from tests.runtime_fixtures import ControlledModel


class OverviewModel(ControlledModel):
    def __init__(self):
        super().__init__()
        self.overview_calls: list[ModelInput] = []
        self.bad_citation = False

    async def generate(self, call: ModelInput) -> ModelReply:
        if not call.prompt_version.startswith("competitor-overview-"):
            return await super().generate(call)
        self.overview_calls.append(call)
        ref = call.context["sources"][0]["id"]
        if self.bad_citation:
            ref = "00000000-0000-0000-0000-000000000001"
        if "profile" in call.prompt_version:
            data = {
                "company": "Synthetic Alpha Company",
                "founded_year": 2020,
                "country": "Synthetic region",
                "category": "Developer tools",
                "website": "https://alpha.example/",
                "description": "Synthetic product for team workflow automation.",
                "findings": [
                    {
                        "statement": "Fresh synthesized decision: shared workflows suit teams.",
                        "evidence_ids": [ref],
                    }
                ],
                "field_sources": {
                    field: [ref]
                    for field in [
                        "company",
                        "founded_year",
                        "country",
                        "category",
                        "website",
                        "description",
                    ]
                },
            }
        else:
            data = {
                "findings": [
                    {
                        "statement": "Fresh synthesized decision: shared workflows suit teams.",
                        "evidence_ids": [ref],
                    }
                ]
            }
        return ModelReply(data=data, model="synthetic-overview-provider", usage=None)
