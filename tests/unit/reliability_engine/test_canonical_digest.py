"""Unit tests for canonical JSON domain validation and SHA-256 digest parity."""

from __future__ import annotations

import hashlib
import math
from decimal import Decimal

import pytest

from trustops_reliability.evaluation.canonical import (
    CanonicalJsonError,
    canonical_json_bytes,
    compute_arguments_digest,
    inspect_canonical_json_domain,
    validate_canonical_json_domain,
)
from trustops_sdk import schema_validator


def test_empty_object_and_nested_dictionaries() -> None:
    assert validate_canonical_json_domain({}) is True
    assert canonical_json_bytes({}) == b"{}"
    assert compute_arguments_digest({}) == "sha256:" + hashlib.sha256(b"{}").hexdigest()

    nested = {"outer": {"z": 2, "a": 1}, "tags": ["p1", "p2"]}
    assert validate_canonical_json_domain(nested) is True
    assert canonical_json_bytes(nested) == b'{"outer":{"a":1,"z":2},"tags":["p1","p2"]}'


def test_unicode_null_booleans_lists_and_integers() -> None:
    payload = {
        "flag_true": True,
        "flag_false": False,
        "empty": None,
        "items": [1, -42, True, False, None, "Caf\u00e9 \u2014 Cr\u00e8me"],
        "min_i64": -(2**63),
        "max_i64": 2**63 - 1,
    }
    assert validate_canonical_json_domain(payload) is True
    raw = canonical_json_bytes(payload).decode("utf-8")
    assert "Caf\u00e9 \u2014 Cr\u00e8me" in raw
    assert '"empty":null' in raw
    assert '"flag_true":true' in raw
    assert '"flag_false":false' in raw

    # Precomposed NFC vs decomposed NFD Unicode boundary behavior.
    assert validate_canonical_json_domain({"note": "Caf\u00e9"}) is True
    nfd = {"note": "Cafe\u0301"}
    assert validate_canonical_json_domain(nfd) is False
    with pytest.raises(CanonicalJsonError):
        compute_arguments_digest(nfd)

    assert validate_canonical_json_domain({"too_big": 2**63}) is False
    assert validate_canonical_json_domain({"too_small": -(2**63) - 1}) is False


def test_unpaired_surrogates_rejected() -> None:
    for surrogate in ("\ud800", "\udfff", "prefix\ud800suffix"):
        payload = {"text": surrogate}
        assert validate_canonical_json_domain(payload) is False
        with pytest.raises(CanonicalJsonError):
            canonical_json_bytes(payload)
        with pytest.raises(CanonicalJsonError):
            compute_arguments_digest(payload)


def test_raw_float_nan_and_infinity_rejection() -> None:
    assert validate_canonical_json_domain({"amount": 12.5}, allow_floats=False) is False
    assert validate_canonical_json_domain({"amount": 12.5}, allow_floats=True) is True
    assert canonical_json_bytes({"amount": 12.5}, allow_floats=True) == b'{"amount":12.5}'

    with pytest.raises(CanonicalJsonError):
        compute_arguments_digest({"amount": 12.5})

    for non_finite in (math.nan, math.inf, -math.inf):
        assert validate_canonical_json_domain({"v": non_finite}, allow_floats=False) is False
        assert validate_canonical_json_domain({"v": non_finite}, allow_floats=True) is False
        with pytest.raises(CanonicalJsonError):
            compute_arguments_digest({"v": non_finite}, allow_floats=True)


def test_unsupported_types_and_invalid_keys_rejected() -> None:
    for bad_obj in (
        {"amount": Decimal("10.00")},
        {"pair": (1, 2)},
        {"bag": {1, 2}},
        {"obj": object()},
    ):
        assert validate_canonical_json_domain(bad_obj) is False
        with pytest.raises(CanonicalJsonError):
            compute_arguments_digest(bad_obj)

    for bad_dict in (
        {1: "int_key"},
        {"": "empty_key"},
        {"bad key": "space"},
        {"bad/key": "slash"},
        {"bad\nkey": "newline"},
        {"key\n": "trailing_newline"},
        {"cl\u00e9": "non_ascii_key"},
    ):
        assert validate_canonical_json_domain(bad_dict) is False
        with pytest.raises(CanonicalJsonError):
            compute_arguments_digest(bad_dict)


def test_exact_parity_with_sdk_canonical_json_test_vectors() -> None:
    documented_vectors = [
        (
            {"z_key": 1, "a_key": "value", "m_key": True},
            '{"a_key":"value","m_key":true,"z_key":1}',
            "sha256:6e5aaa32864f091389ecbc3adf91587a1677e1c280453416dd91b3c5b973b013",
        ),
        (
            {"supplier_id": "SUP-088", "note": "Caf\u00e9 \u2014 Cr\u00e8me", "quantity": 20},
            '{"note":"Caf\u00e9 \u2014 Cr\u00e8me","quantity":20,"supplier_id":"SUP-088"}',
            "sha256:1847323fd0c2840352ef5fa6da1bf7969a05572aa8fade6b7e16f57878095c96",
        ),
        (
            {"optional_field": None, "present_field": "ok"},
            '{"optional_field":null,"present_field":"ok"}',
            "sha256:b279c37e774c002972060d73291c77e54ee751e7a1e78b6e2458515708933e17",
        ),
    ]

    for obj, expected_json, expected_digest in documented_vectors:
        assert canonical_json_bytes(obj) == expected_json.encode("utf-8")
        assert compute_arguments_digest(obj) == expected_digest
        assert compute_arguments_digest(obj) == schema_validator.compute_arguments_digest(obj)

    for sdk_obj, sdk_json, sdk_digest in schema_validator.CANONICAL_JSON_TEST_VECTORS:
        assert canonical_json_bytes(sdk_obj) == sdk_json.encode("utf-8")
        assert compute_arguments_digest(sdk_obj) == sdk_digest


def test_oversized_integer_diagnostic_is_bounded() -> None:
    """Minor #1: Oversized ints (>4300 digits) never raise ValueError or echo raw digits."""
    huge_pos = 10**5000
    huge_neg = -(10**5000)

    for value, expected_neg in ((huge_pos, False), (huge_neg, True)):
        violations = inspect_canonical_json_domain({"big": value})
        assert len(violations) == 1
        msg = violations[0]
        assert f"bit_length={value.bit_length()}" in msg
        assert f"negative={expected_neg}" in msg
        assert "1000000000" not in msg
        assert validate_canonical_json_domain({"big": value}) is False
        with pytest.raises(CanonicalJsonError) as exc_info:
            compute_arguments_digest({"big": value})
        assert f"bit_length={value.bit_length()}" in str(exc_info.value)
