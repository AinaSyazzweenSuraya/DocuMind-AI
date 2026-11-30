"""Unit tests for receipt/contract schemas and the schema_for/lenient_for lookups (task 22.3)."""
import pytest
from pydantic import ValidationError

from app.schemas.contract import ContractLenient, ContractSchema
from app.schemas.extraction import lenient_for, schema_for
from app.schemas.invoice import InvoiceLenient, InvoiceSchema
from app.schemas.receipt import ReceiptLenient, ReceiptSchema


def test_one_strict_and_one_lenient_model_per_type():
    assert schema_for("invoice") is InvoiceSchema
    assert schema_for("receipt") is ReceiptSchema
    assert schema_for("contract") is ContractSchema
    assert lenient_for("invoice") is InvoiceLenient
    assert lenient_for("receipt") is ReceiptLenient
    assert lenient_for("contract") is ContractLenient


def test_receipt_strict_requires_document_number():
    data = {"merchant_name": "Shop", "transaction_date": "2024-01-02", "total_amount": "5.00"}
    with pytest.raises(ValidationError) as exc:
        ReceiptSchema.model_validate(data)
    assert any(e["loc"] == ("document_number",) for e in exc.value.errors())
    assert ReceiptSchema.model_validate({**data, "document_number": "R-1"}).document_number == "R-1"


@pytest.mark.parametrize("name", ["unclassified", "bogus", ""])
def test_unknown_type_raises(name):
    with pytest.raises(ValueError):
        schema_for(name)
    with pytest.raises(ValueError):
        lenient_for(name)


def test_lenient_models_keep_invalid_values_and_extra_keys():
    r = ReceiptLenient.model_validate({"transaction_date": "not a date", "total_amount": "1,5", "x": 1})
    assert r.transaction_date == "not a date" and r.model_extra == {"x": 1}
    c = ContractLenient.model_validate({"effective_date": "soon", "contract_value": "about 5"})
    assert c.effective_date == "soon"


def test_contract_strict_requires_parties_and_rejects_bad_date():
    with pytest.raises(ValidationError) as exc:
        ContractSchema.model_validate({"effective_date": "soon"})
    locs = {e["loc"] for e in exc.value.errors()}
    assert ("parties",) in locs and ("effective_date",) in locs
