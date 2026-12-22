"""Author-frozen labels and template families, not model-generated gold answers."""

import hashlib
import json
import random
from pathlib import Path
from typing import Any

from evaluation.research.contracts import TARGETS, Case, digest

VERSION = "spyglass-research-v1"
CORE = [
    "product_capability",
    "pricing_analysis",
    "user_sentiment",
    "market_landscape",
    "swot_analysis",
]
SCENARIOS = [
    "general_analysis",
    "ecommerce",
    "internet_product",
    "hardware_iot",
    "ai_llm",
    "finance",
]
ADVANCED = ["business_model", "strategic_recommendation"]
PRODUCTS = [
    "Notion",
    "飞书",
    "钉钉",
    "企业微信",
    "Figma",
    "Slack",
    "Jira",
    "Cursor",
    "Shopify",
    "Stripe",
    "Zoom",
    "Asana",
    "HubSpot",
    "Linear",
    "Confluence",
    "Canva",
    "Windsurf",
    "GitHub Copilot",
    "Microsoft Teams",
    "腾讯文档",
]
DOMAINS = [
    "AI 代码编辑器",
    "企业协作文档",
    "项目管理工具",
    "在线设计协作",
    "视频会议软件",
    "电商建站平台",
    "客户关系管理",
    "智能手机",
    "智能家居",
    "支付服务",
    "数据分析工具",
    "团队即时通讯",
    "低代码平台",
    "AI 搜索助手",
    "笔记与知识管理",
]
PAIRS = [
    ("Notion", "Confluence"),
    ("飞书", "钉钉"),
    ("Figma", "Penpot"),
    ("Slack", "Microsoft Teams"),
    ("Cursor", "Windsurf"),
    ("Shopify", "WooCommerce"),
    ("Jira", "Linear"),
    ("Zoom", "Google Meet"),
    ("Canva", "Adobe Express"),
    ("HubSpot", "Zoho CRM"),
]


def _case(
    module: str,
    index: int,
    group: str,
    data: dict[str, Any],
    gold: dict[str, Any],
    provenance: str = "authored_template",
) -> Case:
    return Case.model_validate(
        {
            "id": f"{module}-{index:03d}",
            "module": module,
            "group": group,
            "split": "dev" if int(digest(group)[:8], 16) % 5 == 0 else "test",
            "provenance": provenance,
            "input": data,
            "expected": gold,
        }
    )


def _intents() -> list[Case]:
    rows = []
    greetings = [
        "你好",
        "您好",
        "Hello",
        "Hi",
        "早上好",
        "晚上好",
        "在吗",
        "介绍一下你自己",
        "你能做什么",
        "介绍一下这个系统的功能",
    ]
    tasks = [
        "调研{p}的主要竞品，对比功能、价格与用户评价。",
        "请围绕{p}做竞品分析，给出与同领域产品的差异。",
        "以{p}为研究对象，分析优势、风险和定价策略。",
        "你好，帮我研究一下{p}的竞品，重点看产品能力。",
        "研究目标是{p}，请补充同类产品并形成对比报告。",
    ]
    domains = [
        "调研{p}领域的代表产品，做平级比较。",
        "分析{p}市场，不预设某一家为目标产品。",
        "请为{p}赛道选择可比产品并分析商业模式。",
        "你好，我想了解{p}领域的竞争格局。",
        "研究主题是{p}，请先建议同一领域的比较名单。",
    ]
    batches = []
    for i in range(15):
        product, topic = PRODUCTS[i], DOMAINS[i]
        for variant in range(5):
            batches.append(
                (
                    f"product/{product}",
                    tasks[variant].format(p=product),
                    {
                        "intent": "research",
                        "scope_type": "product",
                        "required_competitors": [product],
                    },
                )
            )
            batches.append(
                (
                    f"domain/{topic}",
                    domains[variant].format(p=topic),
                    {"intent": "research", "scope_type": "domain", "required_competitors": []},
                )
            )
    for greeting in greetings:
        for prefix, suffix in [("", ""), ("", "！"), ("", "。"), ("请问，", "？"), ("", "，谢谢")]:
            batches.append(
                (f"greeting/{greeting}", prefix + greeting + suffix, {"intent": "greeting"})
            )
    for i, (group, message, gold) in enumerate(batches, 1):
        rows.append(
            _case(
                "intent",
                i,
                group,
                {"user_message": message, "scenario_skill_id": "general_analysis"},
                gold,
            )
        )
    return rows


def _skills() -> list[Case]:
    candidates = []
    # Gold policy is explicit and frozen independently of production resolve().
    for scenario in SCENARIOS:
        for mode in ("quick", "standard", "deep"):
            for automatic in (False, True):
                for mask in range(4):
                    chosen = [skill for i, skill in enumerate(ADVANCED) if mask & (1 << i)]
                    disabled = chosen if automatic else []
                    recommended = (
                        ADVANCED
                        if mode == "deep"
                        else ["business_model"]
                        if mode == "standard" and scenario in {"ecommerce", "finance"}
                        else []
                    )
                    expected = (
                        [skill for skill in recommended if skill not in disabled]
                        if automatic
                        else chosen
                    )
                    selection = {
                        "mode": mode,
                        "scenario_skill_id": scenario,
                        "advanced_skill_selection": "auto" if automatic else "manual",
                        "advanced_skill_ids": [] if automatic else chosen,
                    }
                    candidates.append((scenario, selection, disabled, expected))
    random.Random(20261130).shuffle(candidates)
    return [
        _case(
            "skills",
            i,
            "skills/" + scenario,
            {"selection": selection, "disabled_advanced": disabled},
            {"skills": [scenario, *CORE, *expected]},
        )
        for i, (scenario, selection, disabled, expected) in enumerate(candidates[:100], 1)
    ]


def _searches() -> list[Case]:
    rows = []
    directions = [
        ("pricing", "official pricing monthly annual plans"),
        ("product", "official documentation core features"),
        ("review", "independent user review limitations"),
        ("market", "target customers positioning competitors"),
        ("changes", "official release notes product changes"),
    ]
    for product in PRODUCTS:
        for category, terms in directions:
            rows.append(
                _case(
                    "search",
                    len(rows) + 1,
                    "search/" + product,
                    {"query": f"{product} {terms}", "product": product, "category": category},
                    {
                        "relevance_criteria": f"Discuss {product}'s {category}, not an "
                        "unrelated similarly named product; contain concrete useful facts."
                    },
                )
            )
    return rows


def _claims() -> list[Case]:
    rows = []
    for i in range(100):
        product = f"CONTROLLED_BenchProduct_{i + 1:03d}"
        for attribute, value in [
            ("monthly_price_usd", 10 + i % 39),
            ("seat_limit", 20 + i),
            ("retention_days", 30 + i % 60),
        ]:
            index = len(rows) + 1
            fact = {"product": product, "attribute": attribute, "value": value}
            ref = f"controlled-source-{index:03d}"
            sources = [
                {"id": ref, "text": json.dumps(fact, sort_keys=True)},
                {
                    "id": ref + "-annual",
                    "text": json.dumps(
                        {"product": product, "attribute": "annual_price_usd", "value": value * 12}
                    ),
                },
                {
                    "id": ref + "-other",
                    "text": json.dumps(
                        {
                            "product": product + "_OTHER",
                            "attribute": attribute,
                            "value": value + 100,
                        }
                    ),
                },
            ]
            random.Random(index).shuffle(sources)
            rows.append(
                _case(
                    "claims",
                    index,
                    "claims/" + product,
                    {
                        "product": product,
                        "attribute": attribute,
                        "sources": sources,
                        "instruction": "Extract the requested frozen fact and quote its source. "
                        "All entities and values are synthetic benchmark facts.",
                    },
                    {"fact": fact, "source_ids": [ref]},
                    "controlled_fact",
                )
            )
    return rows


def _research_tasks(module: str, count: int) -> list[Case]:
    focuses = [
        "功能与典型工作流",
        "定价套餐及计费口径",
        "用户评价与采用障碍",
        "目标客户与市场定位",
        "SWOT及可执行建议",
    ]
    rows = []
    for i in range(count):
        a, b = PAIRS[i % len(PAIRS)]
        focus = focuses[i // len(PAIRS) % len(focuses)]
        rows.append(
            _case(
                module,
                i + 1,
                f"research/{a}/{b}",
                {
                    "user_message": f"对比{a}与{b}，重点研究{focus}，给出有来源的竞品报告。",
                    "products": [a, b],
                    "focus": focus,
                    "mode": ["quick", "standard", "deep"][i % 3],
                    "controlled_fixture": "Alpha implementation-fee repair fixture",
                },
                {"pass_threshold": 0.75},
                "research_task",
            )
        )
    return rows


def generate() -> list[Case]:
    cases = [
        *_intents(),
        *_skills(),
        *_searches(),
        *_claims(),
        *_research_tasks("reports", 50),
        *_research_tasks("reviewer", 30),
        *_research_tasks("parallel", 30),
    ]
    for stage in (
        "product_capability",
        "pricing_analysis",
        "market_landscape",
        "writer",
        "reviewer",
    ):
        for fault in ("runtime_error", "timeout", "cancelled"):
            for repeat in range(2):
                cases.append(
                    _case(
                        "recovery",
                        sum(c.module == "recovery" for c in cases) + 1,
                        f"fault/{stage}",
                        {
                            "stage": stage,
                            "fault": fault,
                            "repeat": repeat,
                            "user_message": "CONTROLLED Alpha study",
                            "mode": "quick",
                        },
                        {},
                        "fault_injection",
                    )
                )
    return cases


def freeze(directory: Path) -> dict[str, Any]:
    if (directory / "manifest.json").exists():
        raise FileExistsError("dataset_exists_create_a_new_version")
    directory.mkdir(parents=True, exist_ok=True)
    cases = generate()
    files = {}
    for module, count in TARGETS.items():
        subset = [case for case in cases if case.module == module]
        if len(subset) != count:
            raise ValueError("dataset_target_count_mismatch")
        data = "".join(case.model_dump_json() + "\n" for case in subset)
        path = directory / f"{module}.jsonl"
        path.write_text(data, encoding="utf-8", newline="\n")
        files[path.name] = {"cases": count, "sha256": hashlib.sha256(data.encode()).hexdigest()}
    manifest = {
        "schema_version": 1,
        "version": VERSION,
        "seed": 20261130,
        "targets": TARGETS,
        "files": files,
        "provenance": "authored template expansion; controlled numeric facts; "
        "research prompts require separately captured predictions and annotations",
        "split_policy": "template/source group stays entirely in dev or test",
    }
    (directory / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def load(directory: Path) -> tuple[dict[str, Any], list[Case]]:
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    cases = []
    for filename, info in manifest["files"].items():
        path = directory / filename
        if path.parent.resolve() != directory.resolve():
            raise ValueError("invalid_dataset_path")
        data = path.read_text(encoding="utf-8")
        if hashlib.sha256(data.encode()).hexdigest() != info["sha256"]:
            raise ValueError("dataset_checksum_mismatch")
        rows = [Case.model_validate_json(line) for line in data.splitlines() if line.strip()]
        if len(rows) != info["cases"]:
            raise ValueError("dataset_count_mismatch")
        cases.extend(rows)
    ids = [case.id for case in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate_case_id")
    groups: dict[str, str] = {}
    for case in cases:
        key = case.module + "/" + case.group
        if key in groups and groups[key] != case.split:
            raise ValueError("group_split_leakage")
        groups[key] = case.split
    return manifest, cases
