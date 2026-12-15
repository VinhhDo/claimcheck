"""Checks for the claim generator (step 01)."""

import itertools
import json
import re
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from claimcheck.datagen.base import DOC_FIELDS, LIMITS, ClaimData, Line, within_limits
from claimcheck.datagen.faults import ALL_FAULTS, CHECK_FAULTS, DEV_MIX, RULEBOOK_READY, TEST_MIX, compatible
from claimcheck.datagen.generator import (
    COUNTS_FILE,
    FAULTS_PER_CLAIM,
    META_FILE,
    build_claim,
    claim_seed,
    field_values,
    generate_claim,
    generate_split,
    plan_split,
    render,
)
from claimcheck.datagen.inject import BLANKABLE, faults_present
from claimcheck.datagen.service_table import BY_DESCRIPTION, SERVICES, services
from claimcheck.datagen.templates import (
    DATE_FORMATS,
    VARIATIONS,
    money,
    render_claim_form,
    render_invoice,
    render_plan_schedule,
)
from claimcheck.io import list_claims, load_answers, load_claim
from claimcheck.schemas import CaseCategory, ClaimFormFields, FaultType, InvoiceFields, Label, PlanFields

SAMPLE = Path(__file__).resolve().parents[1] / "data" / "sample_claim"
SEEDS = range(200)


def sample_data() -> ClaimData:
    """The data of the hand-written claim in data/sample_claim/."""
    return ClaimData(
        plan_id="HP-GOLD-2026",
        plan_name="Gold Health Plan",
        member_id="M-448213",
        member_name="Daniel Reyes",
        date_of_birth=date(1984, 3, 12),
        address="42 Elm Street, Springfield, MA 01103",
        provider_name="Riverside Medical Group",
        invoice_number="RMG-2026-0917",
        coverage_start=date(2026, 1, 1),
        coverage_end=date(2026, 12, 31),
        date_signed=date(2026, 10, 2),
        lines=[
            Line(1, date(2026, 9, 14), "Office visit, evaluation of right knee pain", "office", 18000),
            Line(2, date(2026, 9, 14), "MRI of right knee, without contrast", "imaging", 65000),
            Line(3, date(2026, 9, 21), "Physiotherapy session, therapeutic exercise", "physio", 12500),
            Line(4, date(2026, 9, 28), "Physiotherapy session, therapeutic exercise", "physio", 12500),
            Line(5, date(2026, 9, 28), "Hinged knee brace", "dme", 13500),
        ],
    )


def cents(amount: str) -> int:
    """ "1215.00" -> 121500"""
    return int(Decimal(amount) * 100)


# ---------------------------------------------------------------- templates


def test_default_templates_reproduce_the_sample_claim():
    sample = load_claim(SAMPLE)
    data = sample_data()
    assert render_claim_form(data) == sample.claim_form
    assert render_invoice(data) == sample.invoice
    assert render_plan_schedule(data) == sample.plan_schedule


def test_each_variation_is_written_as_documented():
    data = sample_data()
    form, invoice, plan = render(data)

    long_form, long_invoice, long_plan = render(data, "date_long")
    assert "Date of birth: March 12, 1984" in long_form
    assert "Dates of service: September 14, 2026 to September 28, 2026" in long_form
    assert "Date signed: October 2, 2026" in long_form
    assert "Coverage start date: January 1, 2026" in long_plan
    assert long_invoice == invoice

    short_form, short_invoice, short_plan = render(data, "date_short")
    assert "1     14 Sep 2026 Office visit, evaluation of right knee pain" in short_invoice
    assert "Date of birth: 03/12/1984" in short_invoice
    assert (short_form, short_plan) == (form, plan)

    plain_form, plain_invoice, plain_plan = render(data, "amount_no_comma")
    assert "Total amount claimed: $1215.00" in plain_form
    assert "Total charges: $1215.00" in plain_invoice
    assert plain_plan == plan

    usd_form, usd_invoice, usd_plan = render(data, "amount_usd")
    assert "Total amount claimed: 1,215.00 USD" in usd_form
    assert "Hinged knee brace                              135.00 USD" in usd_invoice
    assert "Balance due: 0.00 USD" in usd_invoice
    assert usd_plan == plan

    # extra spaces: the same text once runs of spaces are made one space
    spaced_form, spaced_invoice, spaced_plan = render(data, "extra_spaces")
    assert "Plan ID:  " in spaced_form
    assert "Coverage end date:  " in spaced_plan
    assert re.sub(" +", " ", spaced_form) == form
    assert re.sub(" +", " ", spaced_plan) == plan
    assert spaced_invoice == invoice

    # field order: the same lines in another order
    ordered_form, ordered_invoice, ordered_plan = render(data, "field_order")
    assert ordered_form != form
    assert sorted(ordered_form.splitlines()) == sorted(form.splitlines())
    assert ordered_form.index("Member name:") < ordered_form.index("Member ID:") < ordered_form.index("Plan ID:")
    assert ordered_form.index("Total amount claimed:") < ordered_form.index("Dates of service:")
    assert (ordered_invoice, ordered_plan) == (invoice, plan)

    both_form, _, _ = render(data, "date_long+amount_usd")
    assert "Date signed: October 2, 2026" in both_form
    assert "Total amount claimed: 1,215.00 USD" in both_form

    with pytest.raises(ValueError):
        render(data, "no_such_variation")


# ---------------------------------------------------------------- every value is in its document

DATE_FIELDS = {"date_of_birth", "patient_dob", "service_from", "service_to", "service_date", "coverage_start", "coverage_end"}
AMOUNT_FIELDS = {"total_claimed", "total_charges", "amount"}


def written_forms(key: str, value: str) -> list[str]:
    """Every way a normalised value may be written in a document."""
    name = key.split(".")[-1]
    if name in DATE_FIELDS:
        return [show(date.fromisoformat(value)) for show in DATE_FORMATS]
    if name in AMOUNT_FIELDS:
        return [money(cents(value), comma, usd) for comma in (True, False) for usd in (True, False)]
    return [value]


def assert_values_appear_in_text(built):
    texts = {"claim_form": built.docs.claim_form, "invoice": built.docs.invoice, "plan": built.docs.plan_schedule}
    for key, value in built.truth.field_values.items():
        if value is None:
            continue
        text = texts[key.split(".")[0]]
        assert any(form in text for form in written_forms(key, value)), (built.style, key, value)


def test_every_field_value_appears_in_its_document():
    for seed in SEEDS:
        for category in [CaseCategory.CLEAN, CaseCategory.FORMAT_VARIATION]:
            assert_values_appear_in_text(build_claim("dev_0001", "dev", category, seed))


# ---------------------------------------------------------------- format variations


def test_format_variation_claims_keep_the_same_answers():
    used = set()
    for seed in SEEDS:
        clean = build_claim("dev_0001", "dev", CaseCategory.CLEAN, seed)
        varied = build_claim("dev_0001", "dev", CaseCategory.FORMAT_VARIATION, seed)
        names = varied.style.split("+")
        used.update(names)

        assert len(names) in (1, 2)
        assert set(names) <= set(VARIATIONS)
        assert varied.docs != clean.docs
        assert varied.truth.field_values == clean.truth.field_values
        assert varied.truth.expected_label == Label.NO_ISSUES_DETECTED
        assert varied.truth.faults == []
        # each variation on its own changes the text of this claim
        for name in names:
            assert render(varied.data, name) != render(varied.data)
    assert used == set(VARIATIONS)


# ---------------------------------------------------------------- clean claims


def test_same_seed_gives_the_same_claim():
    first = generate_claim("dev_0001", "dev", CaseCategory.CLEAN, seed=7)
    again = generate_claim("dev_0001", "dev", CaseCategory.CLEAN, seed=7)
    other = generate_claim("dev_0001", "dev", CaseCategory.CLEAN, seed=8)
    assert first == again
    assert first != other


def test_field_values_have_one_key_per_schema_field():
    schema_keys = (
        [f"claim_form.{name}" for name in ClaimFormFields.model_fields]
        + [f"invoice.{name}" for name in InvoiceFields.model_fields if name != "line_items"]
        + [f"plan.{name}" for name in PlanFields.model_fields if name != "limits"]
    )
    assert sorted(DOC_FIELDS) == sorted(schema_keys)

    values = build_claim("dev_0001", "dev", CaseCategory.CLEAN, seed=1).truth.field_values
    assert set(DOC_FIELDS) <= set(values)
    assert "invoice.line_items.1.amount" in values
    assert "plan.limits.1.category" in values


def test_sample_claim_field_values_are_normalised():
    values = field_values(sample_data())
    assert values["claim_form.member_name"] == "Daniel Reyes"
    assert values["claim_form.total_claimed"] == "1215.00"
    assert values["claim_form.service_to"] == "2026-09-28"
    assert values["invoice.patient_dob"] == "1984-03-12"
    assert values["invoice.line_items.2.amount"] == "650.00"
    assert values["invoice.line_items.5.description"] == "Hinged knee brace"
    assert values["plan.coverage_end"] == "2026-12-31"
    assert values["plan.limits.2.category"] == "Imaging (MRI, CT)"
    assert values["plan.limits.2.limit"] == "up to $2,000 per calendar year"


def test_every_clean_claim_is_consistent():
    for seed in SEEDS:
        built = build_claim("dev_0001", "dev", CaseCategory.CLEAN, seed)
        values = built.truth.field_values
        line_numbers = [line.line_no for line in built.data.lines]

        assert built.truth.expected_label == Label.NO_ISSUES_DETECTED
        assert built.truth.faults == []
        assert None not in values.values()

        # totals
        line_sum = sum(cents(values[f"invoice.line_items.{n}.amount"]) for n in line_numbers)
        assert line_sum == cents(values["invoice.total_charges"]) == cents(values["claim_form.total_claimed"])

        # dates (ISO dates sort like text)
        dates = [values[f"invoice.line_items.{n}.service_date"] for n in line_numbers]
        assert values["plan.coverage_start"] <= min(dates) <= max(dates) <= values["plan.coverage_end"]
        assert values["claim_form.service_from"] == min(dates)
        assert values["claim_form.service_to"] == max(dates)

        # identity
        assert values["claim_form.member_name"] == values["invoice.patient_name"] == values["plan.member_name"]
        assert values["claim_form.date_of_birth"] == values["invoice.patient_dob"]
        assert values["claim_form.member_id"] == values["plan.member_id"]
        assert values["claim_form.plan_id"] == values["plan.plan_id"]

        # limits
        assert within_limits(built.data.lines)


# ---------------------------------------------------------------- the six deterministic faults


def clean_and_faulty(seed: int, fault: FaultType):
    """The same claim without and with one fault, and the keys whose value changed."""
    clean = build_claim("dev_0001", "dev", CaseCategory.CLEAN, seed)
    faulty = build_claim("dev_0001", "dev", CaseCategory.SINGLE_FAULT, seed, [fault])
    before, after = clean.truth.field_values, faulty.truth.field_values
    changed = {key for key in before.keys() | after.keys() if before.get(key) != after.get(key)}
    return clean, faulty, changed


def line_sum(values: dict) -> int:
    return sum(cents(value) for key, value in values.items() if key.endswith(".amount"))


def test_each_fault_function_makes_exactly_its_fault():
    for fault in ALL_FAULTS:
        for seed in SEEDS:
            built = build_claim("dev_0001", "dev", CaseCategory.SINGLE_FAULT, seed, [fault])
            assert [made.fault_type for made in built.truth.faults] == [fault]
            assert built.truth.faults[0].note
            assert built.truth.expected_label == Label.NEEDS_REVIEW
            assert faults_present(built.data) == {fault}
            assert built.style == "default"
            assert_values_appear_in_text(built)


def test_missing_field():
    blanked = set()
    for seed in SEEDS:
        clean, faulty, changed = clean_and_faulty(seed, FaultType.MISSING_FIELD)
        (key,) = changed
        blanked.add(key)
        assert faulty.truth.field_values[key] is None
        assert faulty.truth.faults[0].line_no is None
        # one line of the claim form now ends at its colon
        blank_lines = [line for line in faulty.docs.claim_form.splitlines() if line.endswith(":")]
        assert len(blank_lines) == 1
        assert (faulty.docs.invoice, faulty.docs.plan_schedule) == (clean.docs.invoice, clean.docs.plan_schedule)
    assert blanked == set(BLANKABLE)


def test_identity_mismatch():
    kinds = set()
    for seed in SEEDS:
        clean, faulty, changed = clean_and_faulty(seed, FaultType.IDENTITY_MISMATCH)
        (key,) = changed
        kinds.add(key)
        assert faulty.truth.field_values[key] is not None
        assert faulty.docs.claim_form == clean.docs.claim_form
    assert kinds == {"invoice.patient_name", "invoice.patient_dob", "plan.member_id"}


def test_line_total_error():
    for seed in SEEDS:
        clean, faulty, changed = clean_and_faulty(seed, FaultType.LINE_TOTAL_ERROR)
        values = faulty.truth.field_values
        assert changed == {"invoice.total_charges", "claim_form.total_claimed"}
        assert cents(values["invoice.total_charges"]) != line_sum(values)
        assert cents(values["invoice.total_charges"]) > 0
        # the claim form repeats the printed total, so the form and the invoice agree
        assert values["claim_form.total_claimed"] == values["invoice.total_charges"]


def test_invoice_form_mismatch():
    for seed in SEEDS:
        clean, faulty, changed = clean_and_faulty(seed, FaultType.INVOICE_FORM_MISMATCH)
        values = faulty.truth.field_values
        assert changed == {"claim_form.total_claimed"}
        assert cents(values["invoice.total_charges"]) == line_sum(values)
        assert cents(values["claim_form.total_claimed"]) > 0
        assert faulty.docs.invoice == clean.docs.invoice


def test_date_outside_coverage():
    sides = set()
    for seed in SEEDS:
        clean, faulty, changed = clean_and_faulty(seed, FaultType.DATE_OUTSIDE_COVERAGE)
        values = faulty.truth.field_values
        start, end = values["plan.coverage_start"], values["plan.coverage_end"]
        dates = {line.line_no: values[f"invoice.line_items.{line.line_no}.service_date"] for line in faulty.data.lines}
        outside = [number for number, day in dates.items() if not start <= day <= end]

        assert outside == [faulty.truth.faults[0].line_no]
        sides.add("before" if dates[outside[0]] < start else "after")
        # only dates changed, and the lines are still in date order
        assert all(key.endswith(("service_date", "service_from", "service_to")) for key in changed)
        assert list(dates.values()) == sorted(dates.values())
        assert faulty.data.date_signed > faulty.data.service_to
    assert sides == {"before", "after"}


def test_limit_exceeded():
    category_of = {service.description: service.category for service in SERVICES}
    categories = set()
    for seed in SEEDS:
        clean, faulty, changed = clean_and_faulty(seed, FaultType.LIMIT_EXCEEDED)
        values = faulty.truth.field_values

        # add up the amounts of each category, straight from the right answers
        totals = {}
        for line in faulty.data.lines:
            prefix = f"invoice.line_items.{line.line_no}"
            category = category_of[values[f"{prefix}.description"]]
            totals[category] = totals.get(category, 0) + cents(values[f"{prefix}.amount"])
        over = [
            c for c, total in totals.items() if c in LIMITS and LIMITS[c].kind == "amount" and total > LIMITS[c].value * 100
        ]

        assert len(over) == 1
        categories.add(over[0])
        assert faulty.truth.faults[0].line_no is None
        # only descriptions and amounts changed; the totals follow the lines
        assert all(key.endswith(("description", "amount", "total_charges", "total_claimed")) for key in changed)
        assert cents(values["invoice.total_charges"]) == line_sum(values) == cents(values["claim_form.total_claimed"])
    assert categories == {"imaging", "dme"}


# ---------------------------------------------------------------- several faults in one claim


def test_multi_fault_claims_have_exactly_their_faults():
    for seed in SEEDS:
        built = build_claim("dev_0001", "dev", CaseCategory.MULTI_FAULT, seed)
        types = [made.fault_type for made in built.truth.faults]
        assert len(types) in (2, 3)
        assert len(set(types)) == len(types)
        assert faults_present(built.data) == set(types)
        assert built.truth.expected_label == Label.NEEDS_REVIEW
        assert_values_appear_in_text(built)


def test_every_combination_of_two_or_three_faults():
    for size in (2, 3):
        for combination in itertools.combinations(ALL_FAULTS, size):
            fit_together = all(compatible(a, b) for a, b in itertools.combinations(combination, 2))
            for seed in range(20):
                if fit_together:
                    built = build_claim("dev_0001", "dev", CaseCategory.MULTI_FAULT, seed, list(combination))
                    assert faults_present(built.data) == set(combination)
                else:
                    with pytest.raises(ValueError):
                        build_claim("dev_0001", "dev", CaseCategory.MULTI_FAULT, seed, list(combination))


def test_a_wrong_number_of_faults_is_refused():
    two = [FaultType.MISSING_FIELD, FaultType.LINE_TOTAL_ERROR]
    with pytest.raises(ValueError):
        build_claim("dev_0001", "dev", CaseCategory.CLEAN, 1, two[:1])
    with pytest.raises(ValueError):
        build_claim("dev_0001", "dev", CaseCategory.SINGLE_FAULT, 1, two)
    with pytest.raises(ValueError):
        build_claim("dev_0001", "dev", CaseCategory.MULTI_FAULT, 1, two[:1])
    with pytest.raises(ValueError):
        build_claim("dev_0001", "dev", CaseCategory.MULTI_FAULT, 1, [two[0], two[0]])


def test_a_limit_fault_keeps_the_lines_of_the_judge_faults():
    # A claim of three lines with both judge faults and the limit fault gets a fourth line.
    three = [FaultType.EXCLUDED_SERVICE, FaultType.UNMET_CONDITION, FaultType.LIMIT_EXCEEDED]
    short_claims = 0
    for seed in SEEDS:
        clean = build_claim("dev_0001", "dev", CaseCategory.CLEAN, seed)
        built = build_claim("dev_0001", "dev", CaseCategory.MULTI_FAULT, seed, three)
        assert len(built.data.lines) == max(len(clean.data.lines), 4)
        short_claims += len(clean.data.lines) == 3
        assert faults_present(built.data) == set(three)
        cases = [BY_DESCRIPTION[line.description].case for line in built.data.lines]
        assert cases.count("excluded") == cases.count("unmet_condition") == 1
        assert [line.line_no for line in built.data.lines] == list(range(1, len(built.data.lines) + 1))
        assert_values_appear_in_text(built)
    assert short_claims > 0


# ---------------------------------------------------------------- the rulebook: judge faults and ambiguous claims


def changed_lines(changed: set[str]) -> set[int]:
    """The invoice lines among the keys whose value changed."""
    return {int(key.split(".")[2]) for key in changed if key.startswith("invoice.line_items.")}


@pytest.mark.parametrize(
    "fault, case",
    [(FaultType.EXCLUDED_SERVICE, "excluded"), (FaultType.UNMET_CONDITION, "unmet_condition")],
)
def test_judge_fault(fault, case):
    used = set()
    for seed in SEEDS:
        clean, faulty, changed = clean_and_faulty(seed, fault)
        values = faulty.truth.field_values
        (number,) = changed_lines(changed)
        service = BY_DESCRIPTION[values[f"invoice.line_items.{number}.description"]]
        used.add(service.description)

        assert faulty.truth.faults[0].line_no == number
        assert service.case == case
        assert faulty.truth.acceptable_clauses[number] == list(service.acceptable_clauses)
        assert cents(values[f"invoice.line_items.{number}.amount"]) // 100 in service.prices()
        assert faulty.truth.ambiguous_lines == []
        # one line got another service and amount; the totals follow the lines; no limit is passed
        assert all(key.endswith(("description", "amount", "total_charges", "total_claimed")) for key in changed)
        assert cents(values["invoice.total_charges"]) == line_sum(values) == cents(values["claim_form.total_claimed"])
        assert within_limits(faulty.data.lines)
    # over many claims, every row the dev claims may use is used
    assert used == {service.description for service in services(case, "dev")}


def test_ambiguous_claims():
    used = set()
    for seed in SEEDS:
        clean = build_claim("dev_0001", "dev", CaseCategory.CLEAN, seed)
        built = build_claim("dev_0001", "dev", CaseCategory.AMBIGUOUS, seed)
        before, after = clean.truth.field_values, built.truth.field_values
        changed = {key for key in after if before.get(key) != after.get(key)}
        (number,) = built.truth.ambiguous_lines
        service = BY_DESCRIPTION[after[f"invoice.line_items.{number}.description"]]
        used.add(service.description)

        assert service.case == "ambiguous"
        assert changed_lines(changed) == {number}
        assert built.truth.acceptable_clauses[number] == list(service.acceptable_clauses)
        # no fault of the eight types, but the claim needs review
        assert built.truth.faults == []
        assert faults_present(built.data) == set()
        assert built.truth.expected_label == Label.NEEDS_REVIEW
        assert built.style == "default"
        assert_values_appear_in_text(built)
    assert used == {service.description for service in services("ambiguous", "dev")}

    with pytest.raises(ValueError):
        build_claim("dev_0001", "dev", CaseCategory.AMBIGUOUS, 1, variations=["date_long"])


def test_every_line_has_acceptable_clauses_and_clean_claims_have_only_covered_lines():
    with_look_alike = 0
    for seed in SEEDS:
        built = build_claim("dev_0001", "dev", CaseCategory.CLEAN, seed)
        rows = [BY_DESCRIPTION[line.description] for line in built.data.lines]
        assert all(row.case == "covered" for row in rows)
        assert built.truth.ambiguous_lines == []
        assert built.truth.acceptable_clauses == {
            line.line_no: list(row.acceptable_clauses) for line, row in zip(built.data.lines, rows)
        }
        assert all(line.category == row.category for line, row in zip(built.data.lines, rows))
        with_look_alike += any(row.look_alike for row in rows)
    # some clean claims have a covered look-alike, and most lines are plain
    assert len(SEEDS) * 0.3 < with_look_alike < len(SEEDS) * 0.7


def test_about_half_of_the_lines_are_reworded():
    # Every row the rulebook decides has one reworded row, and both are drawn alike.
    lines = reworded = 0
    for seed in SEEDS:
        for category in (CaseCategory.CLEAN, CaseCategory.MULTI_FAULT):
            built = build_claim("dev_0001", "dev", category, seed)
            lines += len(built.data.lines)
            reworded += sum(bool(BY_DESCRIPTION[line.description].reworded_from) for line in built.data.lines)
    assert 0.45 < reworded / lines < 0.55


def test_dev_claims_never_use_a_test_only_row():
    test_only = {service.description for service in SERVICES if service.test_only}
    seen = {"dev": set(), "test": set()}
    # the test claims draw from twice as many rows, so they need more claims to show every row
    for split, seeds in (("dev", SEEDS), ("test", range(1000))):
        for seed in seeds:
            for category, fault_types in [
                (CaseCategory.AMBIGUOUS, None),
                (CaseCategory.MULTI_FAULT, [FaultType.EXCLUDED_SERVICE, FaultType.UNMET_CONDITION]),
            ]:
                built = build_claim(f"{split}_0001", split, category, seed, fault_types)
                seen[split].update(line.description for line in built.data.lines)
    assert not seen["dev"] & test_only
    assert test_only <= seen["test"]  # over many claims, the test claims use every test-only row
    assert {service.description for service in SERVICES if not service.test_only} <= seen["test"]


# ---------------------------------------------------------------- the plan of a split


def test_final_plan_follows_the_mix_and_the_quota():
    # The final plan, with all eight fault types. Only the plan is made here, no claims.
    for seed in [*range(20), 1001, 2002]:
        slots = plan_split(TEST_MIX, seed, ALL_FAULTS)
        assert [slot.index for slot in slots] == list(range(1, 81))
        assert Counter(slot.category for slot in slots) == Counter(TEST_MIX)

        # every fault type is in 6 or 7 of the 80 claims
        per_fault = Counter(fault for slot in slots for fault in slot.fault_types)
        assert set(per_fault) == set(FaultType)
        assert all(count in (6, 7) for count in per_fault.values())

        for slot in slots:
            assert len(slot.fault_types) in FAULTS_PER_CLAIM[slot.category]
            assert len(set(slot.fault_types)) == len(slot.fault_types)
            assert all(compatible(a, b) for a, b in itertools.combinations(slot.fault_types, 2))

        # the order is shuffled, so the claim ID does not reveal the category
        in_blocks = [category for category, count in TEST_MIX.items() for _ in range(count)]
        assert [slot.category for slot in slots] != in_blocks


def test_plan_spreads_the_usable_faults_evenly():
    for mix in (DEV_MIX, TEST_MIX):
        for seed in [*range(20), 1001, 2002]:
            for fault_types in (CHECK_FAULTS, ALL_FAULTS):
                slots = plan_split(mix, seed, fault_types)
                per_fault = Counter(fault for slot in slots for fault in slot.fault_types)
                assert Counter(slot.category for slot in slots) == Counter(mix)
                assert set(per_fault) == set(fault_types)
                assert max(per_fault.values()) - min(per_fault.values()) <= 1


def test_plan_spreads_the_format_variations_evenly():
    for mix in (DEV_MIX, TEST_MIX):
        for seed in [*range(20), 1001, 2002]:
            slots = plan_split(mix, seed)
            per_variation = Counter(name for slot in slots for name in slot.variations)
            # amount_no_comma only shows in a claim with an amount of $1,000 or more.
            # With the cheaper services of the service table that is under half of
            # the claims, so this one variation can fall up to three behind.
            assert max(per_variation.values()) - min(per_variation.values()) <= 3
            always_visible = [count for name, count in per_variation.items() if name != "amount_no_comma"]
            assert max(always_visible) - min(always_visible) <= 1
            for slot in slots:
                wanted = {
                    CaseCategory.FORMAT_VARIATION: (1, 2),
                    CaseCategory.SINGLE_FAULT: (0, 1),
                    CaseCategory.MULTI_FAULT: (0, 1),
                }.get(slot.category, (0,))
                assert len(set(slot.variations)) == len(slot.variations)
                assert len(slot.variations) in wanted
                # the plan only asks for variations that change the claim, so they are used as planned
                if slot.variations:
                    built = build_claim(
                        "dev_0001",
                        "dev",
                        slot.category,
                        claim_seed(seed, slot.index),
                        list(slot.fault_types),
                        list(slot.variations),
                    )
                    assert built.style == "+".join(sorted(slot.variations))


def faulty_with_variation(slots, category):
    """(claims of this category with a variation, all claims of this category)"""
    of_category = [slot for slot in slots if slot.category == category]
    return len([slot for slot in of_category if slot.variations]), len(of_category)


def test_every_second_faulty_claim_has_one_variation():
    for seed in [*range(20), 1001, 2002]:
        final_test_plan = plan_split(TEST_MIX, seed, ALL_FAULTS)
        assert faulty_with_variation(final_test_plan, CaseCategory.SINGLE_FAULT) == (16, 32)
        assert faulty_with_variation(final_test_plan, CaseCategory.MULTI_FAULT) == (5, 10)

        for fault_types in (CHECK_FAULTS, ALL_FAULTS):
            dev_plan = plan_split(DEV_MIX, seed, fault_types)
            assert faulty_with_variation(dev_plan, CaseCategory.SINGLE_FAULT) == (8, 16)
            assert faulty_with_variation(dev_plan, CaseCategory.MULTI_FAULT) == (2, 5)
            for slot in dev_plan:
                if slot.category in (CaseCategory.CLEAN, CaseCategory.AMBIGUOUS):
                    assert slot.variations == ()


def test_a_variation_does_not_change_the_faults_or_the_answers():
    for seed in range(60):
        for category in (CaseCategory.SINGLE_FAULT, CaseCategory.MULTI_FAULT):
            # pick the fault types once, then build the same claim without and with a variation
            fault_types = [made.fault_type for made in build_claim("dev_0001", "dev", category, seed).truth.faults]
            plain = build_claim("dev_0001", "dev", category, seed, fault_types)
            assert plain.style == "default"
            for name in VARIATIONS:
                varied = build_claim("dev_0001", "dev", category, seed, fault_types, [name])
                assert varied.truth == plain.truth
                assert faults_present(varied.data) == set(fault_types)
                assert len(varied.style.split("+")) == 1
                assert varied.docs != plain.docs
                assert_values_appear_in_text(varied)

    with pytest.raises(ValueError):
        build_claim("dev_0001", "dev", CaseCategory.SINGLE_FAULT, 1, [FaultType.MISSING_FIELD], ["date_long", "field_order"])


def test_planned_variations_are_used_when_they_change_the_claim():
    for seed in SEEDS:
        built = build_claim("dev_0001", "dev", CaseCategory.FORMAT_VARIATION, seed, variations=["date_long", "field_order"])
        assert built.style == "date_long+field_order"

        # amount_no_comma changes nothing when every amount is under $1,000; then another variation is used
        built = build_claim("dev_0001", "dev", CaseCategory.FORMAT_VARIATION, seed, variations=["amount_no_comma"])
        has_large_amount = any("," in money(amount) for amount in [built.data.total, *[line.amount for line in built.data.lines]])
        assert (built.style == "amount_no_comma") == has_large_amount
        assert len(built.style.split("+")) == 1
        assert render(built.data, built.style) != render(built.data)

    with pytest.raises(ValueError):
        build_claim("dev_0001", "dev", CaseCategory.CLEAN, 1, variations=["date_long"])
    with pytest.raises(ValueError):
        build_claim("dev_0001", "dev", CaseCategory.FORMAT_VARIATION, 1, variations=["no_such_variation"])


def test_category_of_a_claim_id_does_not_depend_on_the_fault_types():
    with_six = plan_split(DEV_MIX, 1001, CHECK_FAULTS)
    with_eight = plan_split(DEV_MIX, 1001, ALL_FAULTS)
    assert [slot.category for slot in with_six] == [slot.category for slot in with_eight]
    assert plan_split(DEV_MIX, 1001) == plan_split(DEV_MIX, 1001)


# ---------------------------------------------------------------- a whole split


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_split_is_saved_and_loads_back(tmp_path, capsys):
    answers = generate_split("dev", DEV_MIX, seed=5, out_dir=tmp_path)
    planned = plan_split(DEV_MIX, 5)
    counts = json.loads((tmp_path / COUNTS_FILE).read_text(encoding="utf-8"))
    skipped_ids = [row["claim_id"] for row in counts["skipped_claims"]]

    # saved claims and answers load back
    assert load_answers(tmp_path) == {answer.claim_id: answer for answer in answers}
    assert [docs.claim_id for docs in list_claims(tmp_path)] == [answer.claim_id for answer in answers]
    assert all(re.fullmatch(r"dev_\d{4}", answer.claim_id) for answer in answers)

    # every planned claim is either made or skipped
    assert len(planned) == 40
    assert len(answers) + len(skipped_ids) == 40
    assert not set(skipped_ids) & {answer.claim_id for answer in answers}

    # while the rulebook is missing, the claims that need it are skipped, with a printed note
    if not RULEBOOK_READY:
        assert skipped_ids == [f"dev_{slot.index:04d}" for slot in planned if slot.needs_rulebook]
        assert len(skipped_ids) > 0
        assert "skipped" in capsys.readouterr().out
        assert all(answer.category != CaseCategory.AMBIGUOUS for answer in answers)
        assert all(made.fault_type in CHECK_FAULTS for answer in answers for made in answer.faults)

    # fault_counts.json agrees with the answers
    per_fault = Counter(made.fault_type.value for answer in answers for made in answer.faults)
    per_category = Counter(answer.category.value for answer in answers)
    assert counts["generated"]["claims"] == len(answers)
    assert counts["generated"]["fault_instances"] == sum(per_fault.values())
    assert {name: n for name, n in counts["generated"]["claims_per_fault_type"].items() if n} == dict(per_fault)
    assert {name: n for name, n in counts["generated"]["claims_per_category"].items() if n} == dict(per_category)
    assert counts["planned"]["claims"] == 40

    # meta.jsonl holds what is needed to make each claim again
    meta = read_jsonl(tmp_path / META_FILE)
    assert [row["claim_id"] for row in meta] == [answer.claim_id for answer in answers]
    assert sum(len(row["reworded_lines"]) for row in meta) == sum(
        group["reworded_lines"] for group in counts["service_rows"].values() if isinstance(group, dict)
    )
    for row in meta:
        fault_types = [FaultType(name) for name in row["fault_types"]]
        again = build_claim(
            row["claim_id"], "dev", CaseCategory(row["category"]), row["seed"], fault_types, row["variations"]
        )
        assert load_claim(tmp_path / row["claim_id"]) == again.docs
        assert load_answers(tmp_path)[row["claim_id"]] == again.truth
        assert_values_appear_in_text(again)


def test_same_seed_gives_the_same_split(tmp_path):
    first = generate_split("dev", DEV_MIX, seed=5, out_dir=tmp_path / "a")
    again = generate_split("dev", DEV_MIX, seed=5, out_dir=tmp_path / "b")
    other = generate_split("dev", DEV_MIX, seed=6, out_dir=tmp_path / "c")
    assert first == again
    assert first != other
    assert list_claims(tmp_path / "a") == list_claims(tmp_path / "b")
    for name in [META_FILE, COUNTS_FILE, "answers.jsonl"]:
        assert (tmp_path / "a" / name).read_text(encoding="utf-8") == (tmp_path / "b" / name).read_text(encoding="utf-8")


def test_each_claim_has_its_own_seed():
    seeds = [claim_seed(1001, index) for index in range(1, 41)] + [claim_seed(2002, index) for index in range(1, 81)]
    assert len(set(seeds)) == 120


def test_old_claim_folders_are_removed(tmp_path):
    (tmp_path / "dev_9999").mkdir()
    (tmp_path / "my_notes").mkdir()
    generate_split("dev", {CaseCategory.CLEAN: 2}, seed=5, out_dir=tmp_path)
    assert not (tmp_path / "dev_9999").exists()
    assert (tmp_path / "my_notes").exists()
