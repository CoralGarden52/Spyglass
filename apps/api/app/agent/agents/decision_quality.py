"""Check decision coverage against the confirmed scope, without judging prose by keywords."""

from app.agent.runtime.contracts import Issue, ReportDraft


def decision_issues(draft: ReportDraft, names: list[str], valid: set[str]) -> list[Issue]:
    scope = draft.research_scope
    if scope is None:
        return []
    defects = []
    frame = draft.decision_frame
    if frame is None:
        defects.append("缺少研究问题、比较口径、竞品入选理由和分场景判断")
    else:
        selected = [item.competitor_name for item in frame.competitor_selection]
        if set(selected) != set(names) or len(selected) != len(names):
            defects.append("竞品入选理由须恰好覆盖确认名单，不得新增、遗漏或重复产品")
        focal = [
            item.competitor_name
            for item in frame.competitor_selection
            if item.relationship == "focal"
        ]
        expected = [scope.subject] if scope.scope_type == "product" else []
        if focal != expected:
            defects.append("目标产品分类须符合确认范围，领域调研不得指定目标产品")
        if len({item.scenario.strip() for item in frame.scenario_decisions}) != len(
            frame.scenario_decisions
        ):
            defects.append("场景判断须覆盖不同用户任务，不得重复凑数")
        for item in frame.scenario_decisions:
            if not set(item.preferred_products) <= set(names) or len(
                set(item.preferred_products)
            ) != len(item.preferred_products):
                defects.append("场景推荐只可使用确认名单中的产品，不能重复")
        if any(str(ref) not in valid for ref in frame.evidence_ids):
            defects.append("入选理由和场景判断须引用本轮有效证据")
    if any(
        not action.owner_role or not action.time_horizon or not action.validation_plan
        for action in draft.actions
    ):
        defects.append("每项建议须有建议负责角色、建议阶段和可执行验证方案")
    if not defects:
        return []
    return [
        Issue(
            type="schema_error",
            target="writer",
            description="决策框架不完整：" + "；".join(dict.fromkeys(defects)),
            repair_request=(
                "保留有效结论与正文，补齐 decision_frame 和建议的 owner_role、"
                "time_horizon、validation_plan；区分事实、分析判断与建议，"
                "无资料不能推导为不支持或落后，不能编造预算、团队承诺或效果数字。"
            ),
        )
    ]
