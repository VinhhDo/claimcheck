"""Step 01 (Role 1): random data for one clean claim.

A clean claim has no faults: the same member, plan and amounts appear in all
three documents, every service date is inside the coverage period, the line
amounts add up to the totals, and no plan limit is exceeded.

The service list below is temporary. Role 3 owns the final service list,
which will replace SERVICES when it is ready.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import date, timedelta

# ---------------------------------------------------------------- input lists

FIRST_NAMES = [
    "Daniel", "Maria", "James", "Aisha", "Robert", "Elena", "Michael", "Priya",
    "David", "Sofia", "Kevin", "Hannah", "Omar", "Grace", "Lucas", "Mei",
    "Thomas", "Fatima", "Brian", "Laura",
]
LAST_NAMES = [
    "Reyes", "Chen", "Walker", "Patel", "Novak", "Okafor", "Bennett", "Silva",
    "Kim", "Moreau", "Hughes", "Rossi", "Larsen", "Nguyen", "Foster", "Ahmed",
    "Murphy", "Costa", "Grant", "Ivanova",
]
STREETS = ["Elm Street", "Oak Avenue", "Maple Road", "Cedar Lane", "Pine Street", "Lake Drive"]
CITIES = [
    ("Springfield", "MA", "01103"),
    ("Worcester", "MA", "01608"),
    ("Hartford", "CT", "06103"),
    ("Providence", "RI", "02903"),
    ("Portland", "ME", "04101"),
]
PROVIDERS = [
    "Riverside Medical Group", "Lakeside Clinic", "Northgate Health Center",
    "Harbor View Physicians", "Summit Orthopedics", "Greenfield Family Practice",
    "Bayview Medical Associates", "Hillcrest Care Clinic",
]
PLANS = [
    ("HP-GOLD-2026", "Gold Health Plan"),
    ("HP-SILVER-2026", "Silver Health Plan"),
    ("HP-BRONZE-2026", "Bronze Health Plan"),
]

COVERAGE_START = date(2026, 1, 1)
COVERAGE_END = date(2026, 12, 31)
ANNUAL_MAXIMUM = 50_000  # dollars


@dataclass(frozen=True)
class Limit:
    """One plan limit, as it appears in the plan schedule."""

    label: str  # the text in the plan schedule
    text: str  # the limit as written
    kind: str  # "none", "amount" (dollars per year) or "count" (services per year)
    value: int = 0


LIMITS = {
    "office": Limit("Office visits", "no annual limit", "none"),
    "imaging": Limit("Imaging (MRI, CT)", "up to $2,000 per calendar year", "amount", 2000),
    "physio": Limit("Physiotherapy", "up to 20 sessions per calendar year", "count", 20),
    "dme": Limit("Durable medical equipment (braces, crutches)", "up to $500 per calendar year", "amount", 500),
}


@dataclass(frozen=True)
class Service:
    description: str
    category: str  # a key of LIMITS
    low: int  # price range in dollars
    high: int


SERVICES = [
    Service("Office visit, evaluation of right knee pain", "office", 150, 220),
    Service("Office visit, follow-up", "office", 90, 150),
    Service("Office visit, evaluation of lower back pain", "office", 150, 220),
    Service("MRI of right knee, without contrast", "imaging", 550, 900),
    Service("MRI of lumbar spine, without contrast", "imaging", 700, 1100),
    Service("CT scan of chest, without contrast", "imaging", 400, 700),
    Service("Physiotherapy session, therapeutic exercise", "physio", 100, 140),
    Service("Physiotherapy session, manual therapy", "physio", 100, 140),
    Service("Hinged knee brace", "dme", 110, 180),
    Service("Pair of forearm crutches", "dme", 60, 110),
]

# ---------------------------------------------------------------- claim data


@dataclass
class Line:
    line_no: int
    service_date: date
    description: str
    category: str
    amount: int  # in cents, so sums are exact


@dataclass
class ClaimData:
    plan_id: str
    plan_name: str
    member_id: str
    member_name: str
    date_of_birth: date
    address: str
    provider_name: str
    invoice_number: str
    coverage_start: date
    coverage_end: date
    date_signed: date
    lines: list[Line] = field(default_factory=list)
    relationship: str = "Self"
    # What one document says when it differs from the shared data above.
    # Only faults write here. Key: a name from DOC_FIELDS. Value: the same
    # type as the shared value, or None for a field left blank.
    overrides: dict = field(default_factory=dict)

    @property
    def total(self) -> int:
        """Sum of the line amounts, in cents."""
        return sum(line.amount for line in self.lines)

    @property
    def service_from(self) -> date:
        return min(line.service_date for line in self.lines)

    @property
    def service_to(self) -> date:
        return max(line.service_date for line in self.lines)

    def says(self, key: str):
        """What one document says for one field, e.g. says("invoice.patient_name").

        Returns a str, a date, an amount in cents, or None for a blank field.
        The templates and the right answers both read the documents through
        this method, so the texts and the answers cannot disagree.
        """
        if key in self.overrides:
            return self.overrides[key]
        # The member copies the total printed on the invoice onto the claim form.
        printed_total = self.overrides.get("invoice.total_charges", self.total)
        shared = {
            "claim_form.plan_id": self.plan_id,
            "claim_form.member_id": self.member_id,
            "claim_form.member_name": self.member_name,
            "claim_form.date_of_birth": self.date_of_birth,
            "claim_form.provider_name": self.provider_name,
            "claim_form.service_from": self.service_from,
            "claim_form.service_to": self.service_to,
            "claim_form.total_claimed": printed_total,
            "invoice.invoice_number": self.invoice_number,
            "invoice.patient_name": self.member_name,
            "invoice.patient_dob": self.date_of_birth,
            "invoice.total_charges": printed_total,
            "plan.plan_id": self.plan_id,
            "plan.member_id": self.member_id,
            "plan.member_name": self.member_name,
            "plan.coverage_start": self.coverage_start,
            "plan.coverage_end": self.coverage_end,
        }
        return shared[key]


# One key per field of ClaimFormFields, InvoiceFields and PlanFields in
# claimcheck/schemas.py. Invoice lines and plan limits are lists, so they are
# not in this list; the generator adds them to the right answers itself.
DOC_FIELDS = [
    "claim_form.plan_id",
    "claim_form.member_id",
    "claim_form.member_name",
    "claim_form.date_of_birth",
    "claim_form.provider_name",
    "claim_form.service_from",
    "claim_form.service_to",
    "claim_form.total_claimed",
    "invoice.invoice_number",
    "invoice.patient_name",
    "invoice.patient_dob",
    "invoice.total_charges",
    "plan.plan_id",
    "plan.member_id",
    "plan.member_name",
    "plan.coverage_start",
    "plan.coverage_end",
]


def exceeded_limits(lines: list[Line]) -> list[str]:
    """The categories (keys of LIMITS) whose yearly limit these lines go over.

    The limits are per calendar year. The generator assumes the member has no
    earlier claims in that year, so only the lines of this one claim count.
    """
    over = []
    years = sorted({line.service_date.year for line in lines})
    for category, limit in LIMITS.items():
        for year in years:
            in_year = [line for line in lines if line.category == category and line.service_date.year == year]
            too_much = limit.kind == "amount" and sum(line.amount for line in in_year) > limit.value * 100
            too_many = limit.kind == "count" and len(in_year) > limit.value
            if too_much or too_many:
                over.append(category)
                break
    return over


def within_limits(lines: list[Line]) -> bool:
    """True if no plan limit is exceeded by these lines."""
    return not exceeded_limits(lines)


def _random_lines(rng: random.Random) -> list[Line]:
    """3 to 6 service lines over at most three weeks, inside the coverage period."""
    first = COVERAGE_START + timedelta(days=rng.randint(4, 320))
    n_lines = rng.randint(3, 6)
    offsets = sorted(rng.randint(0, 21) for _ in range(n_lines))
    lines = []
    for i, offset in enumerate(offsets, start=1):
        service = rng.choice(SERVICES)
        dollars = rng.randrange(service.low, service.high + 1, 5)
        lines.append(Line(i, first + timedelta(days=offset), service.description, service.category, dollars * 100))
    return lines


def make_clean_claim(rng: random.Random) -> ClaimData:
    """Random data for one claim with no faults."""
    lines = _random_lines(rng)
    while not within_limits(lines):
        lines = _random_lines(rng)

    plan_id, plan_name = rng.choice(PLANS)
    provider = rng.choice(PROVIDERS)
    initials = "".join(word[0] for word in provider.split())
    city, state, zip_code = rng.choice(CITIES)
    last_date = max(line.service_date for line in lines)

    return ClaimData(
        plan_id=plan_id,
        plan_name=plan_name,
        member_id=f"M-{rng.randint(100000, 999999)}",
        member_name=f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}",
        date_of_birth=date(rng.randint(1950, 2005), rng.randint(1, 12), rng.randint(1, 28)),
        address=f"{rng.randint(1, 250)} {rng.choice(STREETS)}, {city}, {state} {zip_code}",
        provider_name=provider,
        invoice_number=f"{initials}-2026-{rng.randint(1000, 9999)}",
        coverage_start=COVERAGE_START,
        coverage_end=COVERAGE_END,
        date_signed=last_date + timedelta(days=rng.randint(2, 10)),
        lines=lines,
    )
