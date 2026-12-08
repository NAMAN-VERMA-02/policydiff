import copy

from app.compare import RED, compare_amount, compare_policies, match_items, normalize_name
from app.models import clean_policy, empty_policy

BASE = clean_policy({
    "named_insured": "Maple Street Bakery LLC", "policy_number": "GL-100", "carrier": "Acme Mutual",
    "effective_date": "01/01/2025", "expiry_date": "01/01/2026", "premium": "$4,000",
    "coverages": [
        {"name": "General Liability", "limit": "$1,000,000", "deductible": "$500"},
        {"name": "Business Personal Property", "limit": "$250,000", "deductible": "$1,000"},
        {"name": "Hired Auto", "limit": "$500,000", "deductible": ""},
    ],
    "endorsements": ["Additional Insured - Landlord", "Water Backup"],
    "exclusions": ["Pollution"],
})


def renewal(**changes):
    new = copy.deepcopy(BASE)
    new["effective_date"], new["expiry_date"] = "01/01/2026", "01/01/2027"
    new.update(changes)
    return new


def titles(report, level):
    return [c.title for c in report["changes"] if c.level == level]


def test_identical_policies_have_no_changes():
    report = compare_policies(BASE, copy.deepcopy(BASE))
    assert report["changes"] == []
    assert report["unchanged_coverages"] == 3
    assert report["summary"][0] == "We found nothing to flag."


def test_renewal_with_only_new_dates_is_quiet():
    assert compare_policies(BASE, renewal())["changes"] == []


def test_money_formats_are_equal():
    new = renewal(coverages=[dict(c, limit="1M") if c["name"] == "General Liability" else c for c in BASE["coverages"]])
    assert compare_policies(BASE, new)["changes"] == []


def test_lower_limit_is_red_and_higher_is_green():
    lower = renewal(coverages=[dict(c, limit="$500,000") if c["name"] == "General Liability" else c for c in BASE["coverages"]])
    higher = renewal(coverages=[dict(c, limit="2M") if c["name"] == "General Liability" else c for c in BASE["coverages"]])
    assert titles(compare_policies(BASE, lower), "red") == ["Lower limit: General Liability"]
    assert titles(compare_policies(BASE, higher), "green") == ["Higher limit: General Liability"]


def test_higher_deductible_red_lower_green():
    higher = renewal(coverages=[dict(c, deductible="$5,000") if c["name"] == "General Liability" else c for c in BASE["coverages"]])
    lower = renewal(coverages=[dict(c, deductible="$250") if c["name"] == "General Liability" else c for c in BASE["coverages"]])
    assert titles(compare_policies(BASE, higher), "red") == ["Higher deductible: General Liability"]
    assert titles(compare_policies(BASE, lower), "green") == ["Lower deductible: General Liability"]


def test_premium_up_is_red_with_percent():
    report = compare_policies(BASE, renewal(premium="$4,400"))
    change = report["changes"][0]
    assert (change.level, change.title) == ("red", "Premium is higher")
    assert "+10.0%" in change.detail


def test_premium_down_is_green():
    assert titles(compare_policies(BASE, renewal(premium="3.5k")), "green") == ["Premium is lower"]


def test_renamed_coverage_is_grey_and_values_still_compared():
    new = renewal(coverages=[
        dict(c, name="Business Personal Property Coverage", limit="$200,000") if c["name"] == "Business Personal Property" else c
        for c in BASE["coverages"]
    ])
    report = compare_policies(BASE, new)
    assert titles(report, "grey") == ["Matched as the same coverage"]
    assert titles(report, "red") == ["Lower limit: Business Personal Property Coverage"]


def test_case_and_punctuation_differences_are_not_changes():
    new = renewal(coverages=[dict(c, name=c["name"].upper() + ".") for c in BASE["coverages"]])
    assert compare_policies(BASE, new)["changes"] == []


def test_dropped_coverage_is_red_and_new_coverage_is_green():
    new = renewal(coverages=BASE["coverages"][:2] + [{"name": "Cyber Liability", "limit": "$100,000", "deductible": ""}])
    report = compare_policies(BASE, new)
    assert titles(report, "red") == ["Coverage dropped: Hired Auto"]
    assert titles(report, "green") == ["New coverage: Cyber Liability"]


def test_endorsement_removed_red_added_green():
    new = renewal(endorsements=["Water Backup", "Equipment Breakdown"])
    report = compare_policies(BASE, new)
    assert titles(report, "red") == ["Endorsement removed: Additional Insured - Landlord"]
    assert titles(report, "green") == ["New endorsement: Equipment Breakdown"]


def test_new_exclusion_red_and_removed_exclusion_green():
    assert titles(compare_policies(BASE, renewal(exclusions=["Pollution", "Mold"])), "red") == ["New exclusion: Mold"]
    assert titles(compare_policies(BASE, renewal(exclusions=[])), "green") == ["Exclusion removed: Pollution"]


def test_missing_sections_on_new_policy():
    report = compare_policies(BASE, renewal(coverages=[], endorsements=[], exclusions=[]))
    assert len(titles(report, "red")) == 1 + 3 + 2
    assert titles(report, "green") == ["Exclusion removed: Pollution"]


def test_missing_sections_on_old_policy():
    old = clean_policy({"named_insured": "Maple Street Bakery LLC"})
    report = compare_policies(old, BASE)
    assert titles(report, "red") == ["No coverages were found on the old policy", "New exclusion: Pollution", "Premium is higher"]
    assert "New coverage: General Liability" in titles(report, "green")


def test_limit_that_disappears_is_red_and_one_that_appears_is_green():
    assert compare_amount("$1,000,000", "", True)[0] == "red"
    assert compare_amount("", "$1,000,000", True)[0] == "green"
    assert compare_amount("", "$500", False)[0] == "red"
    assert compare_amount("$500", "None", False)[0] == "green"


def test_split_limits_mixed_direction_is_red():
    level, detail = compare_amount("$100,000 / $300,000", "$250,000 / $250,000", True)
    assert level == "red" and "up, some down" in detail


def test_percent_vs_dollar_deductible_asks_for_a_check():
    level, detail = compare_amount("$1,000", "2%", False)
    assert level == "red" and "please check" in detail


def test_text_only_limits_that_differ_ask_for_a_check():
    assert compare_amount("Included", "Excluded", True)[0] == "red"
    assert compare_amount("Included", "included", True) is None


def test_gap_between_policies_is_red():
    report = compare_policies(BASE, renewal(effective_date="02/15/2026"))
    assert titles(report, "red") == ["There is a gap between the two policies"]
    assert "45 days" in report["changes"][0].detail


def test_changed_insured_name_is_red_but_formatting_is_not():
    assert titles(compare_policies(BASE, renewal(named_insured="Riverside Cafe Inc")), "red") == ["Named insured is different"]
    assert compare_policies(BASE, renewal(named_insured="MAPLE STREET BAKERY, LLC"))["changes"] == []


def test_new_policy_number_is_only_grey():
    assert titles(compare_policies(BASE, renewal(policy_number="GL-200")), "grey") == ["Policy number is different"]


def test_changes_sorted_red_green_grey_and_summary_counts():
    new = renewal(policy_number="X", premium="$5,000", exclusions=[], endorsements=BASE["endorsements"][:1])
    report = compare_policies(BASE, new)
    assert [c.level for c in report["changes"]] == ["red", "red", "green", "grey"]
    assert report["summary"][0] == "2 changes need your attention."
    assert report["summary"][2] == "1 change in the client's favour, 1 small wording change."


def test_summary_single_change_grammar():
    assert compare_policies(BASE, renewal(premium="$9,000"))["summary"][0] == "1 change needs your attention."


def test_match_items_pairs_each_item_once():
    pairs, removed, added = match_items(["Water Backup", "Water Backup Coverage"], ["Water Backup"])
    assert len(pairs) == 1 and len(removed) == 1 and added == []


def test_normalize_name():
    assert normalize_name("Bus. Personal Property & Equipment!") == "bus personal property equipment"


def test_two_empty_policies_are_not_an_all_clear():
    report = compare_policies(empty_policy(), empty_policy())
    assert [c.level for c in report["changes"]] == [RED, RED]
    assert report["summary"][0].startswith("2 changes")


def test_different_exclusion_is_not_a_small_wording_change():
    old, new = empty_policy(), empty_policy()
    old["coverages"] = new["coverages"] = [{"name": "General Liability", "limit": "1M", "deductible": ""}]
    old["exclusions"], new["exclusions"] = ["Exclusion - Designated Work"], ["Exclusion - Designated Operations"]
    change = compare_policies(old, new)["changes"][0]
    assert change.level == RED and change.title == "Wording changed on an exclusion"


def test_common_coverage_synonyms_are_matched_and_shown_as_matched_as():
    pairs = [("Contents", "Personal Property"), ("GL", "General Liability"), ("Bodily Injury", "BI"),
             ("Medical Payments", "Med Pay"), ("Business Personal Property", "Contents Coverage")]
    for old_name, new_name in pairs:
        old, new = empty_policy(), empty_policy()
        old["coverages"] = [{"name": old_name, "limit": "$5,000", "deductible": ""}]
        new["coverages"] = [{"name": new_name, "limit": "$2,000", "deductible": ""}]
        changes = {c.title: c for c in compare_policies(old, new)["changes"]}
        assert changes["Matched as the same coverage"].detail == f'"{old_name}" on the old policy, matched as "{new_name}" on the new one'
        assert any(title.startswith("Lower limit") for title in changes)
        assert not any(title.startswith("Coverage dropped") for title in changes)


def test_different_coverages_are_not_merged_by_the_synonym_map():
    assert normalize_name("Property Damage") != normalize_name("Bodily Injury")
    assert normalize_name("General Liability Aggregate") != normalize_name("General Liability")
