"""Checks that tie the service table to the rulebook (step 01).

The rulebook (data/rulebook/gold_2026.txt) and the service table
(data/answer_key/service_table.json) were written together. These checks keep
them consistent with each other, with the plan limits and with the invoice
layout.

The rulebook carries no verdict in its headers: a header is a clause ID and a
family. The type of each clause (covered, excluded, conditional, limit) is in
data/answer_key/clause_types.json, which only these checks read.
"""

import json
import re
from collections import Counter
from pathlib import Path

from claimcheck.datagen.base import LIMITS
from claimcheck.datagen.service_table import (
    BY_DESCRIPTION,
    CASES,
    CLAUSE_TYPES,
    COLUMNS,
    SERVICES,
    TABLE_PATH,
    limit_categories_of,
    load_clause_types,
    services,
)

RULEBOOK = Path(__file__).resolve().parents[1] / "data" / "rulebook" / "gold_2026.txt"

# The header of a clause: an ID and a family, and nothing else. A clause is
# the header line and the text lines below it; a line that starts with "#" and
# is not a header is dropped.
HEADER = re.compile(r"^###\s+(?P<clause_id>C-\d+)\s*\|\s*(?P<family>[^|]+?)\s*$")
TYPES = set(CLAUSE_TYPES)

# Clauses that no row of the service table cites. Each one is there on
# purpose: the three limit clauses sit next to the clauses that decide a line
# and must never be the basis of a judgment.
DISTRACTORS = {"C-018", "C-028", "C-038"}

# The ten services of the first generator, which must stay plain covered rows.
ORIGINAL_SERVICES = {
    "Office visit, evaluation of right knee pain": ("office", 150, 220),
    "Office visit, follow-up": ("office", 90, 150),
    "Office visit, evaluation of lower back pain": ("office", 150, 220),
    "MRI of right knee, without contrast": ("imaging", 550, 900),
    "MRI of lumbar spine, without contrast": ("imaging", 700, 1100),
    "CT scan of chest, without contrast": ("imaging", 400, 700),
    "Physiotherapy session, therapeutic exercise": ("physio", 100, 140),
    "Physiotherapy session, manual therapy": ("physio", 100, 140),
    "Hinged knee brace": ("dme", 110, 180),
    "Pair of forearm crutches": ("dme", 60, 110),
}


def read_rulebook() -> list[dict]:
    """The clauses of the rulebook: clause_id, family and text."""
    clauses = []
    for line in RULEBOOK.read_text(encoding="utf-8").splitlines():
        header = HEADER.match(line.strip())
        if header:
            clauses.append({**{key: value.strip() for key, value in header.groupdict().items()}, "lines": []})
        elif clauses and not line.startswith("#"):
            clauses[-1]["lines"].append(line.strip())
    for clause in clauses:
        clause["text"] = " ".join(line for line in clause.pop("lines") if line)
    return clauses


CLAUSES = read_rulebook()
TYPE_OF = load_clause_types()
for _clause in CLAUSES:
    _clause["type"] = TYPE_OF.get(_clause["clause_id"])
ROWS = json.loads(TABLE_PATH.read_text(encoding="utf-8"))


def sentences(text: str) -> list[str]:
    return [sentence.strip() for sentence in re.split(r"(?<=\.)\s+", text) if sentence.strip()]


# ---------------------------------------------------------------- the rulebook file


def test_every_header_line_is_read_as_a_clause():
    # A header with a typo would be dropped and its text added to the clause before it.
    lines = RULEBOOK.read_text(encoding="utf-8").splitlines()
    first_clause = next(index for index, line in enumerate(lines) if HEADER.match(line.strip()))
    for line in lines[first_clause:]:
        if line.startswith("#"):
            assert HEADER.match(line.strip()), line
    assert not any(line.startswith("###") for line in lines[:first_clause])


def test_the_rulebook_states_no_type_and_the_answer_key_has_one_for_every_clause():
    # The third header field told the judge the answer; it must not come back.
    raw = RULEBOOK.read_text(encoding="utf-8")
    for line in raw.splitlines():
        if line.startswith("###"):
            assert line.count("|") == 1, line
    assert list(TYPE_OF) == [clause["clause_id"] for clause in CLAUSES]
    assert set(TYPE_OF.values()) == TYPES
    # the words for the types and for the judge's answers are not in the header notes either
    notes = [line for line in raw.splitlines() if line.startswith("#") and not line.startswith("###")]
    assert not re.search(r"conditional|covered \||excluded \|", "\n".join(notes))


def test_clause_ids_types_and_count():
    ids = [clause["clause_id"] for clause in CLAUSES]
    assert ids == [f"C-{number:03d}" for number in range(1, 56)]  # 55 clauses, unique, in order
    assert {clause["type"] for clause in CLAUSES} == TYPES
    assert Counter(clause["type"] for clause in CLAUSES) == {"covered": 16, "conditional": 13, "excluded": 23, "limit": 3}


def test_families():
    families = Counter(clause["family"] for clause in CLAUSES)
    # the four families with a plan limit use the exact labels of the plan schedule
    assert {limit.label for limit in LIMITS.values()} <= set(families)
    # every family is one block of the file
    in_file_order = [clause["family"] for clause in CLAUSES]
    assert len([1 for before, after in zip(in_file_order, in_file_order[1:]) if before != after]) == len(families) - 1
    # one limit clause for each plan limit that has a number, and none for the others
    with_limit_clause = Counter(clause["family"] for clause in CLAUSES if clause["type"] == "limit")
    assert with_limit_clause == {limit.label: 1 for limit in LIMITS.values() if limit.kind != "none"}


def test_clause_text_follows_the_writing_rules():
    for clause in CLAUSES:
        text, clause_id = clause["text"], clause["clause_id"]
        assert 20 <= len(text.split()) <= 50, clause_id
        assert text.isascii(), clause_id
        assert text.endswith("."), clause_id
        assert "$" not in text, clause_id  # no amounts: the plan limits stay in the plan schedule
        assert not re.search(r"gold|silver|bronze", text, re.IGNORECASE), clause_id  # one rulebook for all plans
        assert not re.search(r"C-\d", text), clause_id  # every clause can be read alone
        # the type in the answer key is what the text says
        states_a_condition = re.search(r"only when|must state|line states|invoice line", text)
        if clause["type"] == "conditional":
            assert "only when" in text and "does not meet this condition" in text, clause_id
        if clause["type"] == "covered":
            assert "covered" in text and "excluded" not in text and not states_a_condition, clause_id
        if clause["type"] == "excluded":
            assert "excluded" in text and "unless" not in text and not states_a_condition, clause_id
        if clause["type"] == "limit":
            assert "plan schedule" in text and "It does not decide whether" in text, clause_id


def test_no_sentence_is_repeated_in_two_clauses():
    # A quote of a repeated sentence would pass the quote check for both clauses.
    seen = Counter(sentence for clause in CLAUSES for sentence in set(sentences(clause["text"])))
    assert [sentence for sentence, count in seen.items() if count > 1] == []


def test_what_the_parser_tests_of_the_llm_pipeline_expect():
    # Those tests also expect a third header field, which is gone on purpose.
    assert len(CLAUSES) >= 20
    assert "Office visits" in CLAUSES[0]["family"]
    assert "MRI" in next(clause["text"] for clause in CLAUSES if clause["clause_id"] == "C-003")


# ---------------------------------------------------------------- the service table


def test_table_columns_and_values():
    descriptions = [row["description"] for row in ROWS]
    assert len(set(descriptions)) == len(descriptions)
    for row in ROWS:
        assert tuple(row) == COLUMNS, row["description"]
        assert 0 < len(row["description"]) <= 45, row["description"]  # the invoice column is 47 wide
        assert row["description"].isascii() and row["description"] == row["description"].strip()
        assert row["case"] in CASES
        assert row["limit_category"] in {*LIMITS, "none"}
        assert 0 < row["price_low"] <= row["price_high"]
        assert row["price_low"] % 5 == 0 and row["price_high"] % 5 == 0
        assert isinstance(row["look_alike"], bool) and isinstance(row["test_only"], bool)
        assert isinstance(row["reworded_from"], str)
        assert row["acceptable_clauses"] and len(set(row["acceptable_clauses"])) == len(row["acceptable_clauses"])
    assert len(SERVICES) == len(ROWS)


def test_limit_keyword_rule():
    # A description has the keyword of a plan limit if and only if it counts towards that limit.
    for service in SERVICES:
        expected = [] if service.category == "none" else [service.category]
        assert limit_categories_of(service.description) == expected, service.description


def test_one_line_alone_never_passes_an_amount_limit():
    for service in SERVICES:
        limit = LIMITS.get(service.category)
        if limit and limit.kind == "amount":
            assert service.high <= limit.value, service.description


def test_every_cited_clause_exists_and_fits_the_case():
    for service in SERVICES:
        types = [TYPE_OF[clause_id] for clause_id in service.acceptable_clauses]  # KeyError: no such clause
        if service.case == "excluded":
            assert set(types) == {"excluded"}, service.description
        elif service.case == "unmet_condition":
            assert types == ["conditional"], service.description
        elif service.case == "covered" and service.look_alike:
            assert types == ["conditional"], service.description  # the condition is met
        elif service.case == "covered":
            assert set(types) == {"covered"}, service.description
        else:
            # ambiguous: one conditional clause whose condition is not stated,
            # or two clauses of different types that the line cannot be separated between
            assert types == ["conditional"] or (len(types) == 2 and len(set(types)) == 2), service.description
        assert "limit" not in types, service.description


def test_every_clause_is_cited_or_a_chosen_distractor():
    cited = {clause_id for service in SERVICES for clause_id in service.acceptable_clauses}
    assert set(TYPE_OF) - cited == DISTRACTORS
    # every conditional clause has a row that meets it and a row that does not
    for clause_id, clause_type in TYPE_OF.items():
        if clause_type == "conditional":
            cases = {service.case for service in SERVICES if clause_id in service.acceptable_clauses}
            assert {"covered", "unmet_condition"} <= cases, clause_id


def test_the_ten_original_services_are_plain_covered_rows():
    by_description = {service.description: service for service in SERVICES}
    for description, (category, low, high) in ORIGINAL_SERVICES.items():
        service = by_description[description]
        assert (service.case, service.category, service.low, service.high) == ("covered", category, low, high)
        assert not service.look_alike and not service.test_only and not service.reworded_from
        assert len(service.acceptable_clauses) == 1


def test_every_decided_row_has_one_reworded_row_with_the_same_answer():
    plain = [service for service in SERVICES if not service.reworded_from]
    reworded = [service for service in SERVICES if service.reworded_from]
    # one reworded row for every plain row that the rulebook decides, none for an ambiguous row
    twins = Counter(service.reworded_from for service in reworded)
    assert twins == {service.description: 1 for service in plain if service.case != "ambiguous"}
    for service in reworded:
        original = BY_DESCRIPTION[service.reworded_from]
        assert not original.reworded_from
        for field in ("case", "acceptable_clauses", "category", "low", "high", "look_alike", "test_only"):
            assert getattr(service, field) == getattr(original, field), (service.description, field)
        assert service.description != original.description
    # a reworded row follows its plain row in the file
    order = [service.description for service in SERVICES]
    assert all(order[order.index(s.description) - 1] == s.reworded_from for s in reworded)


def test_enough_rows_of_each_kind_and_about_half_test_only():
    plain = [s for s in SERVICES if not s.reworded_from]  # the reworded rows repeat these
    groups = {
        "excluded": ([s for s in plain if s.case == "excluded"], 8),
        "unmet_condition": ([s for s in plain if s.case == "unmet_condition"], 8),
        "ambiguous": ([s for s in plain if s.case == "ambiguous"], 12),
        "look_alike": ([s for s in plain if s.look_alike], 8),
    }
    for name, (rows, at_least) in groups.items():
        test_only = sum(service.test_only for service in rows)
        assert len(rows) >= at_least, name
        assert 0.35 <= test_only / len(rows) <= 0.65, name
    # only these four groups have test-only rows; the plain covered rows are for both splits
    assert not any(s.test_only for s in SERVICES if s.case == "covered" and not s.look_alike)
    assert all(s.case == "covered" for s in SERVICES if s.look_alike)


def test_each_split_can_always_place_a_judge_fault_or_an_ambiguous_line():
    # A row without an amount limit fits every claim, so placing a line never fails.
    for split in ("dev", "test"):
        for case in ("excluded", "unmet_condition", "ambiguous"):
            rows = services(case, split)
            assert any(service.category not in LIMITS or LIMITS[service.category].kind != "amount" for service in rows)
        # and both amount limits can be passed with two plain lines
        for category, limit in LIMITS.items():
            if limit.kind == "amount":
                dearest = max(s.high for s in services("covered", split, look_alike=False) if s.category == category)
                assert 2 * dearest > limit.value
    # the dev claims have enough rows of their own: more than the claims that need one
    assert len(services("excluded", "dev")) >= 4
    assert len(services("unmet_condition", "dev")) >= 4
    assert len(services("ambiguous", "dev")) >= 6
