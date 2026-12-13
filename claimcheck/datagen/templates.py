"""Step 01 (Role 1): turn the data of one claim into its three text documents.

The default layout copies data/sample_claim/ exactly.

Default formats
---------------
- Dates: 2026-09-14. One exception: the date of birth on the invoice is
  written month first, 09/14/2026.
- Amounts: $1,215.00. One exception: the annual maximum in the plan schedule
  has no cents, $50,000.
- "Label: value" lines have one space after the colon.

Format variations
-----------------
A variation is a harmless change in how a document is written. It never
changes what the document says, so a claim has the same right answers with
or without it. The full list is VARIATIONS below. The parsers of the checks
must accept the default formats and exactly these variations.

Every function takes a `style`: "default", or one or more variation names
joined with "+", for example "date_long+amount_usd".
"""

from __future__ import annotations

from datetime import date

from claimcheck.datagen.base import ANNUAL_MAXIMUM, LIMITS, ClaimData

VARIATIONS = {
    "date_long": "Claim form and plan schedule: every date is written like 'September 14, 2026' "
    "(full English month name, day without a leading zero).",
    "date_short": "Invoice: every service date is written like '14 Sep 2026' "
    "(two-digit day, three-letter English month). The date of birth stays 09/14/2026.",
    "amount_no_comma": "Claim form and invoice: amounts have no thousands comma, '$1215.00'.",
    "amount_usd": "Claim form and invoice: amounts end in USD and have no dollar sign, '1,215.00 USD'.",
    "extra_spaces": "Claim form and plan schedule: the values are lined up in one column, "
    "so there are two or more spaces after each colon.",
    "field_order": "Claim form: the member name comes before the member ID and the plan ID, "
    "and the total amount claimed comes before the dates of service.",
}

MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]


def variations(style: str) -> set[str]:
    """ "default" -> no variations; "date_long+amount_usd" -> those two."""
    names = set() if style == "default" else set(style.split("+"))
    unknown = names - set(VARIATIONS)
    if unknown:
        raise ValueError(f"Unknown format variation: {sorted(unknown)}")
    return names


# ---------------------------------------------------------------- dates and amounts


def iso(d: date) -> str:
    """2026-09-14"""
    return d.isoformat()


def us_date(d: date) -> str:
    """09/14/2026"""
    return d.strftime("%m/%d/%Y")


def long_date(d: date) -> str:
    """September 14, 2026"""
    return f"{MONTHS[d.month - 1]} {d.day}, {d.year}"


def short_date(d: date) -> str:
    """14 Sep 2026"""
    return f"{d.day:02d} {MONTHS[d.month - 1][:3]} {d.year}"


# Every way a date can be written in a document.
DATE_FORMATS = [iso, us_date, long_date, short_date]


def money(cents: int, comma: bool = True, usd: bool = False) -> str:
    """1215000 cents -> "$12,150.00". Without comma: "$12150.00". With usd: "12,150.00 USD"."""
    number = f"{cents / 100:,.2f}" if comma else f"{cents / 100:.2f}"
    return f"{number} USD" if usd else f"${number}"


def _money_for(names: set[str]):
    """The amount format of a claim form or invoice with these variations."""
    return lambda cents: money(cents, comma="amount_no_comma" not in names, usd="amount_usd" in names)


def _show(value, show):
    """Format a value, or keep None when the field is blank."""
    return None if value is None else show(value)


# ---------------------------------------------------------------- layout


def _rows(pairs: list[tuple[str, str | None]], pad_to: int = 0) -> list[str]:
    """ "Label: value" lines. A blank value gives "Label:".

    With pad_to, every value starts in the same column.
    """
    rows = []
    for label, value in pairs:
        if value is None:
            rows.append(f"{label}:")
        elif pad_to:
            rows.append(f"{label + ':':<{pad_to}}{value}")
        else:
            rows.append(f"{label}: {value}")
    return rows


def _document(title: str, blocks: list[list[tuple[str, str | None]]], spaced: bool) -> str:
    """A title, then blocks of "Label: value" lines with an empty line before each block."""
    pad_to = 0
    if spaced:
        pad_to = max(len(label) for block in blocks for label, _ in block) + 3
    lines = [title]
    for block in blocks:
        lines.append("")
        lines.extend(_rows(block, pad_to))
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- the three documents


def render_claim_form(data: ClaimData, style: str = "default") -> str:
    names = variations(style)
    show_date = long_date if "date_long" in names else iso
    show_money = _money_for(names)
    says = data.says

    service_from, service_to = says("claim_form.service_from"), says("claim_form.service_to")
    dates_of_service = None
    if service_from and service_to:
        dates_of_service = f"{show_date(service_from)} to {show_date(service_to)}"

    member = [
        ("Plan ID", says("claim_form.plan_id")),
        ("Member ID", says("claim_form.member_id")),
        ("Member name", says("claim_form.member_name")),
        ("Date of birth", _show(says("claim_form.date_of_birth"), show_date)),
        ("Patient relationship to member", data.relationship),
        ("Address", data.address),
    ]
    claim = [
        ("Provider name", says("claim_form.provider_name")),
        ("Dates of service", dates_of_service),
        ("Total amount claimed", _show(says("claim_form.total_claimed"), show_money)),
        ("Itemized bill attached", "Yes"),
    ]
    signature = [
        ("Member signature", data.member_name),
        ("Date signed", show_date(data.date_signed)),
    ]
    if "field_order" in names:
        member = [member[2], member[1], member[0], *member[3:]]
        claim = [claim[0], claim[2], claim[1], claim[3]]

    return _document("MEMBER REIMBURSEMENT CLAIM FORM", [member, claim, signature], "extra_spaces" in names)


def render_invoice(data: ClaimData, style: str = "default") -> str:
    names = variations(style)
    show_date = short_date if "date_short" in names else iso
    show_money = _money_for(names)
    says = data.says

    header = _rows([
        ("Invoice number", says("invoice.invoice_number")),
        ("Patient", says("invoice.patient_name")),
        ("Date of birth", _show(says("invoice.patient_dob"), us_date)),
    ])
    table = [f"{'Line':<6}{'Date':<12}{'Service':<47}Amount"]
    for line in data.lines:
        table.append(
            f"{line.line_no:<6}{show_date(line.service_date):<12}{line.description:<47}{show_money(line.amount)}"
        )
    printed_total = says("invoice.total_charges")
    totals = _rows([
        ("Total charges", show_money(printed_total)),
        ("Paid by patient", show_money(printed_total)),
        ("Balance due", show_money(0)),
    ])
    return "\n".join([
        data.provider_name.upper(),
        "Itemized Statement",
        "",
        *header,
        "",
        *table,
        "",
        *totals,
    ]) + "\n"


def render_plan_schedule(data: ClaimData, style: str = "default") -> str:
    names = variations(style)
    show_date = long_date if "date_long" in names else iso
    says = data.says

    plan = [
        ("Plan ID", says("plan.plan_id")),
        ("Plan name", data.plan_name),
        ("Member ID", says("plan.member_id")),
        ("Member name", says("plan.member_name")),
    ]
    coverage = [
        ("Coverage start date", show_date(says("plan.coverage_start"))),
        ("Coverage end date", show_date(says("plan.coverage_end"))),
    ]
    limits = [("Annual maximum benefit", money(ANNUAL_MAXIMUM * 100).removesuffix(".00"))]
    limits += [(limit.label, limit.text) for limit in LIMITS.values()]

    return _document("PLAN SCHEDULE", [plan, coverage, limits], "extra_spaces" in names)
