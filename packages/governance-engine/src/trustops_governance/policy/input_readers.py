"""Strict readers for the plain dictionaries a caller sends. Each fails with ``InvalidCheckInput``.

The caller must treat that error as "no verdict, nothing dispatched" (truth tables, AG-08).
``where`` is the dotted location of the parent object; the input root is the empty text.
"""

import re
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

# Decimal alone also accepts "6_000", " 6000 ", "+6000" and "6e3".
PLAIN_DECIMAL = re.compile(r"(?:0|[1-9][0-9]*)(?:\.[0-9]+)?")


class InvalidCheckInput(ValueError):
    """The check input cannot be read. It never means that the proposal is allowed."""


def mapping(value: object, name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise InvalidCheckInput(f"{name}: must be an object")
    return value


def text(parent: Mapping[str, Any], key: str, where: str) -> str:
    value = parent.get(key)
    if not isinstance(value, str):
        raise InvalidCheckInput(f"{_name(where, key)}: must be text")
    return value


def identifier(parent: Mapping[str, Any], key: str, where: str) -> str:
    """Text that names something, so it is never blank."""
    value = text(parent, key, where)
    if not value.strip():
        raise InvalidCheckInput(f"{_name(where, key)}: must not be blank")
    return value


def optional_text(parent: Mapping[str, Any], key: str, where: str) -> str | None:
    value = parent.get(key)
    if value is not None and not isinstance(value, str):
        raise InvalidCheckInput(f"{_name(where, key)}: must be text or null")
    return value


def optional_identifier(parent: Mapping[str, Any], key: str, where: str) -> str | None:
    """An identifier that may be absent. When it is given, it is never blank."""
    return None if parent.get(key) is None else identifier(parent, key, where)


def flag(parent: Mapping[str, Any], key: str, where: str) -> bool:
    value = parent.get(key)
    if not isinstance(value, bool):
        raise InvalidCheckInput(f"{_name(where, key)}: must be true or false")
    return value


def whole_number(parent: Mapping[str, Any], key: str, where: str) -> int:
    value = parent.get(key)
    if type(value) is not int:
        raise InvalidCheckInput(f"{_name(where, key)}: must be a whole number")
    return value


def positive_number(parent: Mapping[str, Any], key: str, where: str) -> int:
    value = whole_number(parent, key, where)
    if value < 1:
        raise InvalidCheckInput(f"{_name(where, key)}: must be at least 1")
    return value


def decimal_text(parent: Mapping[str, Any], key: str, where: str) -> str:
    """A positive amount written as plain decimal text. A number is refused, so no float gets in."""
    value = text(parent, key, where)
    if PLAIN_DECIMAL.fullmatch(value) is None or Decimal(value) <= 0:
        raise InvalidCheckInput(f"{_name(where, key)}: must be a positive decimal such as 16000.00")
    return value


def _name(where: str, key: str) -> str:
    return key if where == "" else f"{where}.{key}"
