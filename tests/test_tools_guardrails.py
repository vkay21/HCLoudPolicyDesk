from hcloudpolicydesk.grounding import unsupported_numbers
from hcloudpolicydesk.policy_facts import extract_facts
from hcloudpolicydesk.router import check_escalation, load_escalation_rules, route
from hcloudpolicydesk.schemas import Department
from hcloudpolicydesk.tools import check_expense_claim, parse_claim


def finance_docs(retriever):
    return retriever.retrieve("hotel meals transport receipts approval limits client", "Finance", k=11)


def test_limits_come_from_policy_text(retriever):
    facts = extract_facts(finance_docs(retriever))
    assert facts["hotel_standard_per_night"].value == 200
    assert facts["hotel_major_city_per_night"].value == 250
    assert "Toronto" in facts["hotel_major_city_per_night"].extra
    assert facts["meal_daily_allowance"].value == 75
    assert facts["mileage_rate"].value == 0.61
    assert facts["manager_approval_max"].value == 1000
    assert all(f.source.endswith(("Accommodation", "Meals", "Transportation", "Approval limits",
                                        "Submitting a claim", "Client meals")) for f in facts.values())


def test_no_policy_means_no_limit():
    """If the policy text isn't retrieved, the calculator must not invent a limit."""
    res = check_expense_claim("420 dollars hotel for 2 nights", docs=[])
    assert res.line_items[0].limit is None
    assert "hotel nightly limit (not found in policy)" in res.missing_info


def test_parse_claim_variants():
    c = parse_claim("Can my travel claim be reimbursed: 420 dollars hotel, 110 dollars meals, 85 dollars transport?")
    assert c["items"] == {"hotel": 420, "meals": 110, "transport": 85}
    assert parse_claim("Can I claim a 420 dollar hotel for a two-day trip?")["days"] == 2
    assert parse_claim("My hotel in Vancouver was $480 for 2 nights")["items"]["hotel"] == 480
    assert parse_claim("meals of 150 dollars for 3 days")["items"]["meals"] == 150


def test_scenario_hotel_over_limit(retriever):
    res = check_expense_claim("Can I claim a 420 dollar hotel for a two-day trip?", finance_docs(retriever))
    hotel = res.line_items[0]
    assert hotel.within_policy is False and "210 per night" in hotel.note and res.needs_director_approval


def test_scenario_major_city_within_limit(retriever):
    res = check_expense_claim("420 dollars hotel, 110 dollars meals, 85 dollars transport, 2 nights in Toronto",
                              finance_docs(retriever))
    assert all(li.within_policy for li in res.line_items)
    assert res.total == 615


def test_missing_trip_length_is_reported(retriever):
    res = check_expense_claim("420 dollars hotel, 110 dollars meals", finance_docs(retriever))
    assert "number of hotel nights" in res.missing_info and "number of travel days" in res.missing_info


def test_grounding_guard_catches_invented_limits():
    evidence = ["Hotel stays are reimbursed up to 200 dollars per night."]
    assert unsupported_numbers("The limit is 300 dollars per night.", evidence) == [300.0]
    assert unsupported_numbers("The limit is 200 dollars per night.", evidence) == []
    assert unsupported_numbers("210 per night", evidence, extra_values=[210]) == []


def test_router_validates_labels(fake_llm_cls):
    assert Department.parse("Marketing") is None
    assert Department.parse("it support") is Department.IT
    d = route("I cannot log in to the VPN from home.", fake_llm_cls(classify="Marketing"))
    assert d.category == "IT Support" and "invalid category" in (d.llm_error or "")


def test_router_keywords_override_wrong_llm(fake_llm_cls):
    d = route("The shared printer is offline.", fake_llm_cls(classify="HR"))
    assert d.category == "IT Support" and "overrode LLM" in d.rule


def test_router_uses_llm_when_keywords_silent(fake_llm_cls):
    d = route("Can I bring my dog to the office on Fridays?", fake_llm_cls(classify="HR"))
    assert d.category == "HR" and d.rule.startswith("LLM decision")


def test_vague_request_is_unclear():
    d = route("I have a question about my trip next month.", None)
    assert d.category == "unclear" and d.clarification_question


def test_word_boundaries_in_router():
    from hcloudpolicydesk.router import keyword_scores
    scores, _ = keyword_scores("my laptop will not carry the load")
    assert scores["HR"] == 0 and scores["Finance"] == 0   # no 'pto' in laptop, no 'car' in carry


def test_escalation_rules(settings):
    rules = load_escalation_rules(settings)
    kinds = {h.kind for h in check_escalation("Can you approve my 9,000 dollar purchase of new servers?", rules)}
    assert kinds == {"out_of_scope", "approval"}
    assert check_escalation("I want to file a formal complaint about my manager", rules)[0].kind == "sensitive"
    assert check_escalation("How many vacation days do I get?", rules) == []
