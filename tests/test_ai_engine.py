import json
from unittest.mock import MagicMock, Mock, patch

import pytest
import requests

from modules.ai_engine import (
    INSUFFICIENT_MEMORY_MESSAGE,
    OLLAMA_CHAT_URL,
    OLLAMA_CONTEXT_TOKENS,
    OLLAMA_MAX_OUTPUT_TOKENS,
    OLLAMA_MODEL,
    ExtractionResult,
    OllamaError,
    check_ollama_connection,
    extract_purchase_order,
    get_ollama_timeout_seconds,
    parse_extraction_response,
)


def response_json(payload: dict[str, object]) -> Mock:
    response = Mock()
    response.raise_for_status.return_value = None
    response.json.return_value = payload
    return response


def model_response(content: str, **extra: object) -> Mock:
    return response_json(
        {
            "message": {"role": "assistant", "content": content},
            "done": True,
            "done_reason": "stop",
            "prompt_eval_count": 100,
            **extra,
        }
    )


def local_session() -> MagicMock:
    session = MagicMock()
    session.__enter__.return_value = session
    session.__exit__.return_value = False
    return session


def test_parses_valid_json_with_multiple_line_items() -> None:
    purchase_order = parse_extraction_response(
        json.dumps(
            {
                "purchase_order_number": "PO-22",
                "purchase_order_date": "2026-03-14",
                "line_items": [
                    {"item_number": "1", "product_name": "Cotton cloth", "quantity": 4},
                    {"item_number": "2", "product_name": "Linen cloth", "quantity": 7},
                ],
            }
        )
    )

    assert purchase_order.purchase_order_number == "PO-22"
    assert len(purchase_order.line_items or []) == 2
    assert purchase_order.subtotal is None


def test_handles_unexpected_json_markdown_fence() -> None:
    purchase_order = parse_extraction_response(
        '```json\n{"purchase_order_number": "PO-22"}\n```'
    )

    assert purchase_order.purchase_order_number == "PO-22"


def test_missing_fields_remain_null() -> None:
    purchase_order = parse_extraction_response("{}")

    assert purchase_order.purchase_order_number is None
    assert purchase_order.buyer_customer_name is None
    assert purchase_order.line_items is None
    assert purchase_order.grand_total is None


def test_missing_line_item_fields_remain_null() -> None:
    purchase_order = parse_extraction_response(
        '{"line_items": [{"product_name": "Cotton cloth"}]}'
    )

    item = purchase_order.line_items[0]
    assert item.product_name == "Cotton cloth"
    assert item.item_number is None
    assert item.quantity is None
    assert item.line_amount is None


def test_placeholder_values_are_treated_as_missing() -> None:
    purchase_order = parse_extraction_response(
        '{"buyer_customer_name": "________", "payment_terms": "N/A"}'
    )

    assert purchase_order.buyer_customer_name is None
    assert purchase_order.payment_terms is None


def test_invalid_numeric_value_fails_schema_validation() -> None:
    with pytest.raises(OllamaError, match="did not match the purchase order fields"):
        parse_extraction_response('{"grand_total": "not-a-number"}')


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("September 3, 2026", "2026-09-03"),
        ("13/04/2026", "2026-04-13"),
        ("2026-04-13", "2026-04-13"),
    ],
)
def test_normalizes_unambiguous_dates(source: str, expected: str) -> None:
    purchase_order = parse_extraction_response(
        json.dumps({"purchase_order_date": source})
    )

    assert purchase_order.purchase_order_date == expected
    assert purchase_order.date_review_flags == ()


def test_preserves_ambiguous_date_and_flags_it_for_review() -> None:
    purchase_order = parse_extraction_response(
        '{"purchase_order_date": "04/05/2026"}'
    )

    assert purchase_order.purchase_order_date == "04/05/2026"
    assert any("Confirm the purchase order date" in item for item in purchase_order.date_review_flags)


def test_extraction_restores_ambiguous_source_date_if_model_normalizes_it() -> None:
    tags = response_json({"models": [{"name": OLLAMA_MODEL}]})
    session = local_session()
    session.get.return_value = tags
    session.post.return_value = model_response(
        '{"purchase_order_date": "2026-04-05"}'
    )
    with patch("modules.ai_engine._new_local_session", return_value=session):
        result = extract_purchase_order(
            "Purchase order date: 04/05/2026",
            timeout=10,
        )

    assert result.purchase_order.purchase_order_date == "04/05/2026"
    assert any("Confirm the purchase order date" in flag for flag in result.purchase_order.date_review_flags)


def test_invalid_json_and_truncated_responses_are_rejected() -> None:
    with pytest.raises(OllamaError, match="invalid JSON"):
        parse_extraction_response("{not json")
    with pytest.raises(OllamaError, match="incomplete"):
        parse_extraction_response('{"purchase_order_number":', done_reason="length")


def test_unexpected_text_around_markdown_fence_is_rejected() -> None:
    with pytest.raises(OllamaError, match="unexpected text"):
        parse_extraction_response('Here is JSON: ```json\n{}\n```')


def test_ollama_connection_failure_is_reported() -> None:
    session = local_session()
    session.get.side_effect = requests.ConnectionError
    with patch("modules.ai_engine._new_local_session", return_value=session):
        status = check_ollama_connection()

    assert not status.connected
    assert not status.model_available
    assert "not responding" in status.message


def test_ai_timeout_is_reported_for_retry() -> None:
    tags = response_json({"models": [{"name": OLLAMA_MODEL}]})
    session = local_session()
    session.get.return_value = tags
    session.post.side_effect = requests.Timeout
    with (
        patch("modules.ai_engine._new_local_session", return_value=session),
    ):
        with pytest.raises(OllamaError, match="timed out"):
            extract_purchase_order("Purchase order PO-22", timeout=0.25)

    from modules.ai_engine import _MODEL_REQUEST_LOCK

    assert _MODEL_REQUEST_LOCK.acquire(blocking=False)
    _MODEL_REQUEST_LOCK.release()


def test_request_timeout_is_configurable_and_validated(monkeypatch) -> None:
    monkeypatch.delenv("LOCAL_AI_TIMEOUT_SECONDS", raising=False)
    monkeypatch.setenv("DOCUFLOW_OLLAMA_TIMEOUT_SECONDS", "42")
    assert get_ollama_timeout_seconds() == 42

    monkeypatch.setenv("LOCAL_AI_TIMEOUT_SECONDS", "17")
    assert get_ollama_timeout_seconds() == 17

    monkeypatch.setenv("LOCAL_AI_TIMEOUT_SECONDS", "invalid")
    with pytest.raises(OllamaError, match="LOCAL_AI_TIMEOUT_SECONDS"):
        get_ollama_timeout_seconds()

    monkeypatch.delenv("LOCAL_AI_TIMEOUT_SECONDS")
    monkeypatch.setenv("DOCUFLOW_OLLAMA_TIMEOUT_SECONDS", "invalid")
    with pytest.raises(OllamaError, match="must be a positive number"):
        get_ollama_timeout_seconds()

    monkeypatch.setenv("DOCUFLOW_OLLAMA_TIMEOUT_SECONDS", "0")
    with pytest.raises(OllamaError, match="must be a positive number"):
        get_ollama_timeout_seconds()


def test_ai_fallback_error_keeps_deterministically_parsed_fields() -> None:
    with patch(
        "modules.ai_engine._extract_with_ollama",
        side_effect=OllamaError("The local AI request timed out."),
    ):
        with pytest.raises(OllamaError) as error:
            extract_purchase_order(
                "PO Number: PO-KEEP-1\nBuyer: North Star Retail\n"
                "Supplier: Example Goods",
                timeout=1,
            )

    partial = error.value.partial_purchase_order
    assert partial is not None
    assert partial.purchase_order_number == "PO-KEEP-1"
    assert partial.buyer_customer_name == "North Star Retail"
    assert partial.supplier_name == "Example Goods"


def test_ai_cannot_reuse_buyer_as_unverified_supplier() -> None:
    buyer = "Northstar Outfitters"
    purchase_order = parse_extraction_response(
        json.dumps(
            {
                "purchase_order_number": "GF-PO-1001",
                "purchase_order_date": "2026-04-12",
                "buyer_customer_name": buyer,
                "supplier_name": buyer,
                "currency": "EUR",
                "delivery_date": "2026-05-10",
                "delivery_address": "18 Harbour Lane, Bristol BS1 4AA",
                "payment_terms": "Net 30 days",
                "line_items": [
                    {
                        "item_number": "10",
                        "product_name": "Linen table runner",
                        "quantity": 120,
                        "unit_of_measurement": "pcs",
                        "unit_price": 8.5,
                        "line_amount": 1020,
                    }
                ],
                "subtotal": 1520,
                "discount": 20,
                "tax": 300,
                "shipping_charges": 45,
                "grand_total": 1845,
            }
        )
    )
    extraction = ExtractionResult(
        purchase_order=purchase_order,
        processing_seconds=0.01,
        model=OLLAMA_MODEL,
    )
    source_text = (
        "BUYER\nSUPPLIER\nNorthstar Outfitters\n18 Harbour Lane\n"
        "Ship to: 18 Harbour Lane, Bristol BS1 4AA"
    )

    with patch("modules.ai_engine._extract_with_ollama", return_value=extraction):
        result = extract_purchase_order(source_text, timeout=1)

    assert result.purchase_order.buyer_customer_name == buyer
    assert result.purchase_order.supplier_name is None
    assert any("no independently labeled supplier value" in flag for flag in result.review_flags)


def test_ai_supplier_matching_delivery_address_is_cleared() -> None:
    source_text = """\
PO Number: PO-ADDRESS-1
Order Date: 2026-03-08
Delivery Date: 2026-04-15
Buyer: Fictional Outfitters
Supplier:
Delivery Address: Bengaluru, Karnataka, India
Currency: INR
Item
Quantity
Unit Price
Amount
Cotton shirts
2
5
10
Subtotal: 10
Discount: 0
Tax: 0
Shipping: 0
Grand Total: 10
"""
    model_order = parse_extraction_response(
        json.dumps(
            {
                "supplier_name": "Delivery Address: Bengaluru, Karnataka, India",
                "delivery_address": "Bengaluru, Karnataka, India",
            }
        )
    )
    response = ExtractionResult(
        purchase_order=model_order,
        processing_seconds=0.01,
        model=OLLAMA_MODEL,
    )

    with patch("modules.ai_engine._extract_with_ollama", return_value=response):
        result = extract_purchase_order(source_text, timeout=1)

    assert result.purchase_order.supplier_name is None
    assert result.purchase_order.delivery_address == "Bengaluru, Karnataka, India"
    assert any("contained the delivery address" in flag for flag in result.review_flags)


def test_ollama_server_error_is_not_misreported_as_connection_failure() -> None:
    tags = response_json({"models": [{"name": OLLAMA_MODEL}]})
    session = local_session()
    session.get.return_value = tags
    error_response = Mock(status_code=500)
    session.post.side_effect = requests.HTTPError(
        "Ollama internal error",
        response=error_response,
    )
    with patch("modules.ai_engine._new_local_session", return_value=session):
        with pytest.raises(OllamaError, match="Ollama returned a server error"):
            extract_purchase_order("Purchase order PO-22")


def test_ollama_memory_error_has_a_friendly_retry_message() -> None:
    tags = response_json({"models": [{"name": OLLAMA_MODEL}]})
    session = local_session()
    session.get.return_value = tags
    error_response = Mock(status_code=500)
    error_response.json.return_value = {
        "error": (
            "runner failed to allocate buffer; unable to allocate CPU_REPACK buffer"
        )
    }
    session.post.side_effect = requests.HTTPError(
        "Ollama internal error",
        response=error_response,
    )
    with patch("modules.ai_engine._new_local_session", return_value=session):
        with pytest.raises(OllamaError) as error:
            extract_purchase_order("Purchase order PO-22")

    assert str(error.value) == INSUFFICIENT_MEMORY_MESSAGE
    assert "CPU_REPACK" not in str(error.value)


def test_extraction_rejects_prompts_that_leave_no_room_for_complete_output() -> None:
    tags = response_json({"models": [{"name": OLLAMA_MODEL}]})
    session = local_session()
    session.get.return_value = tags
    session.post.return_value = model_response(
        '{"purchase_order_number": "PO-22"}',
        prompt_eval_count=1500,
    )
    with patch("modules.ai_engine._new_local_session", return_value=session):
        with pytest.raises(OllamaError, match="No text was shortened"):
            extract_purchase_order("Purchase order PO-22")


def test_extraction_lock_prevents_a_second_ollama_request() -> None:
    from modules.ai_engine import _MODEL_REQUEST_LOCK

    tags = response_json({"models": [{"name": OLLAMA_MODEL}]})
    session = local_session()
    session.get.return_value = tags
    assert _MODEL_REQUEST_LOCK.acquire(blocking=False)
    try:
        with patch("modules.ai_engine._new_local_session", return_value=session):
            with pytest.raises(OllamaError, match="Another document is being processed"):
                extract_purchase_order("Purchase order PO-22", timeout=0.01)
    finally:
        _MODEL_REQUEST_LOCK.release()

    session.post.assert_not_called()


def test_invalid_ollama_response_is_not_reported_as_success() -> None:
    tags = response_json({"models": [{"name": OLLAMA_MODEL}]})
    session = local_session()
    session.get.return_value = tags
    session.post.return_value = model_response("this is not json")
    with (
        patch("modules.ai_engine._new_local_session", return_value=session),
    ):
        with pytest.raises(OllamaError, match="invalid JSON"):
            extract_purchase_order("Purchase order PO-22")


def test_extraction_uses_local_non_streaming_structured_request() -> None:
    tags = response_json({"models": [{"name": OLLAMA_MODEL}]})
    extraction = model_response(
        '{"purchase_order_number": "PO-22"}',
        load_duration=2_000_000_000,
        prompt_eval_duration=3_000_000_000,
        eval_duration=4_000_000_000,
        total_duration=9_000_000_000,
        eval_count=44,
    )
    session = local_session()
    session.get.return_value = tags
    session.post.return_value = extraction
    with (
        patch("modules.ai_engine._new_local_session", return_value=session),
    ):
        result = extract_purchase_order("Purchase order PO-22", timeout=7)

    assert result.purchase_order.purchase_order_number == "PO-22"
    assert result.processing_seconds >= 0
    assert result.model == OLLAMA_MODEL
    assert result.performance is not None
    assert result.performance.model_load_seconds == 2
    assert result.performance.prompt_evaluation_seconds == 3
    assert result.performance.token_generation_seconds == 4
    assert result.performance.server_total_seconds == 9
    assert result.performance.generated_tokens == 44
    session.post.assert_called_once()
    args, kwargs = session.post.call_args
    assert args == (OLLAMA_CHAT_URL,)
    assert kwargs["timeout"] == pytest.approx(7, abs=0.1)
    assert kwargs["allow_redirects"] is False
    assert kwargs["json"]["stream"] is False
    assert kwargs["json"]["keep_alive"] == 0
    assert kwargs["json"]["format"]["type"] == "object"
    assert set(kwargs["json"]["format"]["required"]) == set(
        kwargs["json"]["format"]["properties"]
    )
    assert kwargs["json"]["options"]["temperature"] == 0
    assert kwargs["json"]["options"]["num_ctx"] == OLLAMA_CONTEXT_TOKENS == 2048
    assert kwargs["json"]["options"]["num_predict"] == OLLAMA_MAX_OUTPUT_TOKENS == 640


def test_unavailable_model_is_not_replaced() -> None:
    tags = response_json({"models": [{"name": "a-different-model"}]})
    session = local_session()
    session.get.return_value = tags
    with (
        patch("modules.ai_engine._new_local_session", return_value=session),
    ):
        with pytest.raises(OllamaError, match=OLLAMA_MODEL):
            extract_purchase_order("Purchase order PO-22")

    session.post.assert_not_called()


def test_local_http_session_ignores_environment_proxy_settings() -> None:
    from modules.ai_engine import _new_local_session

    session = _new_local_session()
    try:
        assert session.trust_env is False
    finally:
        session.close()

