"""Validation stage: Validator and DuplicateLookup Protocols (design §3.4)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Protocol, runtime_checkable


@dataclass(frozen=True)
class DuplicateKey:
    values: tuple[str, ...]


@dataclass(frozen=True)
class ValidationRuleResult:
    rule_name: str
    passed: bool
    message: str | None = None

    @property
    def details(self) -> str | None:
        return self.message


@runtime_checkable
class DuplicateLookup(Protocol):
    def has_earlier_duplicate(self, document_id: str, document_type: str, key: DuplicateKey) -> bool: ...


@runtime_checkable
class Validator(Protocol):
    def validate(self, document_id: str, document_type: str, data: dict[str, Any]) -> list[ValidationRuleResult]: ...

_ISO_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_DMY_RE = re.compile(r"^(\d{2})/(\d{2})/(\d{4})$")


def parse_date(v: Any) -> date | None:
    """Parse ISO 8601 (YYYY-MM-DD) or DD/MM/YYYY; None unless a real calendar date."""
    if not isinstance(v, str):
        return None
    s = v.strip()
    try:
        m = _ISO_RE.match(s)
        if m:
            return date(int(m[1]), int(m[2]), int(m[3]))
        m = _DMY_RE.match(s)
        if m:
            return date(int(m[3]), int(m[2]), int(m[1]))
    except ValueError:
        return None
    return None


def parse_money(v: Any) -> Decimal | None:
    """Parse a str or number into a finite Decimal; None when unparseable, NaN or infinite."""
    if isinstance(v, bool) or v is None:
        return None
    try:
        if isinstance(v, Decimal):
            d = v
        elif isinstance(v, (int, float)):
            d = Decimal(str(v))
        elif isinstance(v, str):
            s = re.sub(r"[\s,]", "", v)
            if not s:
                return None
            d = Decimal(s)
        else:
            return None
    except (InvalidOperation, ValueError):
        return None
    return d if d.is_finite() else None

# --------------------------------------------------------------------- rules
MAX_DETAILS = 1000

DATE_FIELDS: dict[str, tuple[str, ...]] = {
    "invoice": ("invoice_date", "due_date"),
    "receipt": ("transaction_date",),
    "contract": ("effective_date", "expiration_date"),
}


def _clip(s: str) -> str:
    return s[:MAX_DETAILS]


def _is_empty(v: Any) -> bool:
    if v is None:
        return True
    if isinstance(v, str):
        return not v.strip()
    if isinstance(v, (list, tuple, dict)):
        return len(v) == 0
    return False


def _required_field_names(document_type: str) -> list[str]:
    from app.schemas.extraction import schema_for

    return [n for n, f in schema_for(document_type).model_fields.items() if f.is_required()]


def required_fields(
    validator: RuleBasedValidator, document_id: str, document_type: str, data: dict[str, Any]
) -> ValidationRuleResult:
    """Every field required by the Strict schema is present and non-empty after trimming."""
    missing = [n for n in _required_field_names(document_type) if _is_empty(data.get(n))]
    if missing:
        return ValidationRuleResult("required_fields", False, _clip("missing or empty: " + ", ".join(missing)))
    return ValidationRuleResult("required_fields", True)


def date_validity(
    validator: RuleBasedValidator, document_id: str, document_type: str, data: dict[str, Any]
) -> ValidationRuleResult:
    """Every present date field parses to a real calendar date (absence is required_fields' concern)."""
    bad = [
        n for n in DATE_FIELDS.get(document_type, ())
        if not _is_empty(data.get(n)) and parse_date(data.get(n)) is None
    ]
    if bad:
        return ValidationRuleResult("date_validity", False, _clip("invalid date: " + ", ".join(bad)))
    return ValidationRuleResult("date_validity", True)


MONEY_MIN = Decimal("0.00")
MONEY_MAX = Decimal("999999999.99")
TOLERANCE = Decimal("0.01")
_CENT = Decimal("0.01")

# Top-level monetary fields per type; line-item lists are checked per row (amount, unit_price).
MONEY_FIELDS: dict[str, tuple[str, ...]] = {
    "invoice": ("subtotal", "tax_amount", "total_amount"),
    "receipt": ("total_amount",),
    "contract": ("contract_value",),
}
LINE_LIST_FIELDS: dict[str, str] = {"invoice": "line_items", "receipt": "items"}
LINE_MONEY_KEYS = ("amount", "unit_price")


def _q(d: Decimal) -> Decimal:
    return d.quantize(_CENT, rounding=ROUND_HALF_UP)


def _monetary_values(document_type: str, data: dict[str, Any]) -> list[tuple[str, Any]]:
    """(field label, raw value) for every present monetary value."""
    out: list[tuple[str, Any]] = []
    for n in MONEY_FIELDS.get(document_type, ()):
        if not _is_empty(data.get(n)):
            out.append((n, data[n]))
    lst = LINE_LIST_FIELDS.get(document_type)
    rows = data.get(lst) if lst else None
    if isinstance(rows, list):
        for i, row in enumerate(rows):
            if not isinstance(row, dict):
                continue
            for k in LINE_MONEY_KEYS:
                if not _is_empty(row.get(k)):
                    out.append((f"{lst}[{i}].{k}", row[k]))
    return out


def numeric_validity(
    validator: RuleBasedValidator, document_id: str, document_type: str, data: dict[str, Any]
) -> ValidationRuleResult:
    """Every present monetary field parses and lies within 0.00..999,999,999.99 (absence is required_fields')."""
    bad: list[str] = []
    for name, raw in _monetary_values(document_type, data):
        d = parse_money(raw)
        if d is None:
            bad.append(f"{name} (not a number)")
        elif d < MONEY_MIN or d > MONEY_MAX:
            bad.append(f"{name} (out of range 0.00 to 999999999.99)")
    if bad:
        return ValidationRuleResult("numeric_validity", False, _clip("invalid amount: " + ", ".join(bad)))
    return ValidationRuleResult("numeric_validity", True)


def total_consistency(
    validator: RuleBasedValidator, document_id: str, document_type: str, data: dict[str, Any]
) -> ValidationRuleResult:
    """Invoice: sum(line amounts) + tax == total within 0.01. Not applicable (pass) without a total or line amounts."""
    name = "total_consistency"
    if _is_empty(data.get("total_amount")):
        return ValidationRuleResult(name, True)
    total = parse_money(data.get("total_amount"))
    if total is None:
        return ValidationRuleResult(name, False, _clip("unparseable: total_amount"))
    tax = Decimal(0)
    if not _is_empty(data.get("tax_amount")):
        tax = parse_money(data.get("tax_amount"))
        if tax is None:
            return ValidationRuleResult(name, False, _clip("unparseable: tax_amount"))
    rows = data.get("line_items")
    amounts: list[Decimal] = []
    if isinstance(rows, list):
        for i, row in enumerate(rows):
            raw = row.get("amount") if isinstance(row, dict) else None
            if _is_empty(raw):
                continue
            a = parse_money(raw)
            if a is None:
                return ValidationRuleResult(name, False, _clip(f"unparseable: line_items[{i}].amount"))
            amounts.append(a)
    if not amounts:
        return ValidationRuleResult(name, True)
    expected = sum(amounts, Decimal(0)) + tax
    diff = total - expected
    if abs(diff) <= TOLERANCE:
        return ValidationRuleResult(name, True)
    return ValidationRuleResult(
        name, False, _clip(f"expected {_q(expected)}, found {_q(total)}, difference {_q(diff)}")
    )


class DuplicateKeyError(ValueError):
    """A duplicate-key field is missing or unparseable; ``field`` names it."""

    def __init__(self, field: str) -> None:
        super().__init__(field)
        self.field = field


# Key fields per type (design 7.2.1). Kinds: s = string, m = amount, d = date, p = party list.
DUPLICATE_KEY_FIELDS: dict[str, tuple[tuple[str, str], ...]] = {
    "invoice": (("vendor_name", "s"), ("invoice_number", "s"), ("total_amount", "m")),
    "receipt": (("merchant_name", "s"), ("document_number", "s"), ("total_amount", "m")),
    "contract": (("parties", "p"), ("effective_date", "d")),
}


def normalize_text(v: Any) -> str | None:
    """Trim, collapse inner whitespace, casefold. None for non-text or empty values."""
    if isinstance(v, bool) or not isinstance(v, (str, int)):
        return None
    s = " ".join(str(v).split()).casefold()
    return s or None


def build_duplicate_key(document_type: str, data: dict[str, Any]) -> DuplicateKey:
    """Normalised duplicate key; raises DuplicateKeyError naming the first missing or unparseable field."""
    if document_type not in DUPLICATE_KEY_FIELDS:
        raise DuplicateKeyError("document_type")
    values: list[str] = []
    for name, kind in DUPLICATE_KEY_FIELDS[document_type]:
        raw = data.get(name)
        if kind == "s":
            t = normalize_text(raw)
            if t is None:
                raise DuplicateKeyError(name)
            values.append(t)
        elif kind == "m":
            d = parse_money(raw)
            if d is None:
                raise DuplicateKeyError(name)
            values.append(str(_q(d)))
        elif kind == "d":
            dt = parse_date(raw)
            if dt is None:
                raise DuplicateKeyError(name)
            values.append(dt.isoformat())
        else:  # party names
            names = [normalize_text(p) for p in raw] if isinstance(raw, list) else []
            if not names or any(n is None for n in names):
                raise DuplicateKeyError(name)
            values.append("\x1f".join(sorted(names)))  # type: ignore[type-var]
    return DuplicateKey(tuple(values))


def duplicate(
    validator: RuleBasedValidator, document_id: str, document_type: str, data: dict[str, Any]
) -> ValidationRuleResult:
    """Fail when an earlier-uploaded document of the same type has the same normalised key."""
    try:
        key = build_duplicate_key(document_type, data)
    except DuplicateKeyError as exc:
        return ValidationRuleResult("duplicate", False, _clip(f"unparseable key field: {exc.field}"))
    if validator._dups.has_earlier_duplicate(document_id, document_type, key):
        return ValidationRuleResult("duplicate", False, "an earlier uploaded document has the same key")
    return ValidationRuleResult("duplicate", True)


class RuleBasedValidator:
    """Deterministic rule engine over lenient data (design 7.1). Never writes status or rows."""

    RULES = {
        "invoice": [required_fields, date_validity, numeric_validity, duplicate, total_consistency],
        "receipt": [required_fields, date_validity, numeric_validity, duplicate],
        "contract": [required_fields, date_validity, numeric_validity, duplicate],
    }

    def __init__(self, duplicates: DuplicateLookup) -> None:
        self._dups = duplicates

    def validate(self, document_id: str, document_type: str, data: dict[str, Any]) -> list[ValidationRuleResult]:
        out: list[ValidationRuleResult] = []
        for rule in self.RULES[document_type]:
            try:
                out.append(rule(self, document_id, document_type, data))
            except Exception as exc:  # a rule that cannot run is a FAIL; the others continue (Req 7.8)
                out.append(ValidationRuleResult(rule.__name__, False, _clip(f"cannot run: {exc}")))
        return out
