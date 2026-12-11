from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ReviewLineItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_number: str | None = None
    product_description: str | None = None
    quantity: str | None = None
    unit_of_measurement: str | None = None
    unit_price: str | None = None
    line_amount: str | None = None


class ReviewData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    purchase_order_number: str | None = None
    purchase_order_date: str | None = None
    buyer_customer_name: str | None = None
    supplier_name: str | None = None
    currency: str | None = None
    delivery_date: str | None = None
    delivery_address: str | None = None
    payment_terms: str | None = None
    line_items: list[ReviewLineItem] = Field(default_factory=list)
    subtotal: str | None = None
    discount: str | None = None
    tax: str | None = None
    shipping_charges: str | None = None
    grand_total: str | None = None


class ProcessDocumentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    parent_document_id: str | None = None


class ReviewPatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision_id: str | None = None
    reviewed_data: ReviewData
    parent_document_id: str | None = None


class ValidationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reviewed_data: ReviewData | None = None
    expected_revision_id: str | None = None


class ApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    employee_confirmed: bool = False
    warnings_acknowledged: bool = False
    expected_revision_id: str
    authorization_method: Literal[
        "employee_signature",
        "company_seal",
        "signature_and_seal",
    ]
    signature_consent: bool = False
    password: str = Field(min_length=1, max_length=256)


class AuthorizationRevocationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision_id: str
    reason: str = Field(min_length=1, max_length=1000)


class RejectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    employee_name: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=1, max_length=2000)
    expected_revision_id: str


class CorrectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=2000)
    expected_revision_id: str


class DocumentPage(BaseModel):
    items: list[dict[str, Any]]
    page: int
    page_size: int
    total: int
    pages: int
