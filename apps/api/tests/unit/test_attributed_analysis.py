from app.domain.attributed_analysis import attributed_analysis


def test_explicit_product_ownership_wins_over_a_shared_source():
    own = {"competitor_name": "Alpha", "statement": "Alpha advantage", "evidence_ids": ["shared"]}
    other = {"competitor_name": "Beta", "statement": "Beta advantage", "evidence_ids": ["shared"]}
    result = attributed_analysis({"strengths": [own, other]}, {"shared"}, "Alpha")
    assert result == {"strengths": [own]}


def test_legacy_facts_still_need_matching_evidence_and_do_not_mutate_the_input():
    fact = {"statement": "Legacy fact", "evidence_ids": ["own"]}
    analysis = {"strengths": [fact], "risks": [{"statement": "Other", "evidence_ids": ["other"]}]}
    assert attributed_analysis(analysis, {"own"}, "Alpha") == {"strengths": [fact]}
    assert len(analysis["risks"]) == 1
