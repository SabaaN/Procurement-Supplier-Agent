"""Answers Groq rejected only because the JSON came back as text are used, not thrown away."""
import pytest

from app.devices.power_supply import PowerSupplyExtraction
from app.services import llm


class Rejected(Exception):
    """Shaped like groq.BadRequestError: the details are in .body."""

    def __init__(self, code, generation):
        super().__init__(f"Error code: 400 - {code}")
        self.body = {"error": {"message": "...", "type": "invalid_request_error", "code": code,
                               "failed_generation": generation}}


class Client:
    def __init__(self, error):
        self.error = error

    def with_structured_output(self, schema, include_raw=False):
        return self

    def invoke(self, messages):
        raise self.error


# the exact answer from a real search log (Mean Well's series page)
MEAN_WELL = ('{\n  "brand": null,\n  "certifications": null,\n  "cooling": null,\n  "currency": null,\n'
             '  "dc_ok": null,\n  "efficiency": null,\n  "input_voltage": null,\n  "ip_rating": null,\n'
             '  "is_listing_page": true,\n  "is_product_page": false,\n  "is_right_device_type": null,\n'
             '  "moq": null,\n  "mounting": null,\n  "operating_temperature": null,\n  "output_current": null,\n'
             '  "output_power": null,\n  "output_voltage": null,\n  "part_number": null,\n  "pfc": null,\n'
             '  "price": null,\n  "supplier": null,\n  "title": null\n}')


def test_json_written_as_text_is_used():
    out = llm.structured_invoke(Client(Rejected("tool_use_failed", MEAN_WELL)), PowerSupplyExtraction, [])
    assert out.is_listing_page and not out.is_product_page


def test_a_tool_call_written_as_text_is_used():
    text = 'Sure: {"name": "PowerSupplyExtraction", "arguments": {"is_product_page": true, "output_voltage": "24 V"}}'
    out = llm.structured_invoke(Client(Rejected("output_parse_failed", text)), PowerSupplyExtraction, [])
    assert out.is_product_page and out.output_voltage == "24 V"


@pytest.mark.parametrize("code, text", [
    ("output_parse_failed", "We need extract a single product? Page is series list, not specific product."),
    ("tool_use_failed", '{"is_product_page": "maybe"'),  # broken JSON
    ("tool_use_failed", '{"title": "no required field"}'),  # not valid for the schema
    ("rate_limit_exceeded", MEAN_WELL),  # a different kind of error: never rescued
])
def test_unusable_answers_still_fail(code, text):
    with pytest.raises(Rejected):
        llm.structured_invoke(Client(Rejected(code, text)), PowerSupplyExtraction, [])


def test_other_errors_are_raised_as_they_are():
    with pytest.raises(ConnectionError):
        llm.structured_invoke(Client(ConnectionError("offline")), PowerSupplyExtraction, [])
