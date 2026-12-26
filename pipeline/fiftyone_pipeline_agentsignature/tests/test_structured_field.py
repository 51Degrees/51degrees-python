# *********************************************************************
# This Original Work is copyright of 51 Degrees Mobile Experts Limited.
# Copyright 2026 51 Degrees Mobile Experts Limited, Davidson House,
# Forbury Square, Reading, Berkshire, United Kingdom RG1 3EU.
#
# This Original Work is licensed under the European Union Public Licence
# (EUPL) v.1.2 and is subject to its terms as set out below.
#
# If a copy of the EUPL was not distributed with this file, You can obtain
# one at https://opensource.org/licenses/EUPL-1.2.
#
# The 'Compatible Licences' set out in the Appendix to the EUPL (as may be
# amended by the European Commission) shall be deemed incompatible for
# the purposes of the Work and the provisions of the compatibility
# clause in Article 5 of the EUPL shall not apply.
#
# If using the Work as, or as part of, a network application, by
# including the attribution notice(s) required under Article 5 of the EUPL
# in the end user terms of the application under an appropriate heading,
# such notice(s) shall fulfill the requirements of that article.
# *********************************************************************

"""
The structured field parser and serializer, against the conformance suite of
the IETF HTTP Working Group and the rules of RFC 8941.
"""

import base64
import json
import os
from decimal import Decimal

import pytest

from fiftyone_pipeline_agentsignature.structured_field import (
    Item,
    Token,
    parse_dictionary,
    parse_item,
    serialize,
)

SUITE_FOLDER = os.path.join(
    os.path.dirname(__file__), "fixtures", "structured_field_tests")

SUITE_FILES = (
    "binary.json",
    "boolean.json",
    "dictionary.json",
    "examples.json",
    "item.json",
    "key-generated.json",
    "number.json",
    "param-dict.json",
    "string-generated.json",
    "string.json",
    "token-generated.json",
    "token.json",
)

MUST_FAIL = "must fail"
CAN_FAIL = "can fail"
UNSUPPORTED = "unsupported type"
MUST_PARSE = "must parse"


def _uses_unsupported_type(raw):
    # A Date is written as '@' then seconds, and a Display String as '%'
    # then a quoted string. RFC 9651 added both and the parser reads neither.
    index = 0
    while index < len(raw):
        character = raw[index]
        if character == '"':
            index += 1
            while index < len(raw) and raw[index] != '"':
                if raw[index] == "\\":
                    index += 1
                index += 1
        elif character == "@":
            return True
        elif character == "%" and raw[index + 1:index + 2] == '"':
            return True
        index += 1
    return False


def _load_cases():
    cases = []
    for name in SUITE_FILES:
        with open(os.path.join(SUITE_FOLDER, name), encoding="utf-8") as f:
            for case in json.load(f):
                if case["header_type"] == "list":
                    continue
                raw = ", ".join(case["raw"])
                canonical = ", ".join(case.get("canonical", case["raw"]))
                if case.get("must_fail"):
                    bucket = MUST_FAIL
                elif case.get("can_fail"):
                    bucket = CAN_FAIL
                elif _uses_unsupported_type(raw):
                    bucket = UNSUPPORTED
                else:
                    bucket = MUST_PARSE
                cases.append(pytest.param(
                    case["header_type"],
                    raw,
                    case.get("expected"),
                    canonical,
                    bucket,
                    id=name + " / " + case["name"]))
    return cases


CASES = _load_cases()


def _from_base32(text):
    padded = text + "=" * (-len(text) % 8)
    return base64.b32decode(padded)


def _expected_value(value):
    if isinstance(value, dict):
        if value["__type"] == "token":
            return Token(value["value"])
        if value["__type"] == "binary":
            return _from_base32(value["value"])
        raise AssertionError("unsupported expected type " + value["__type"])
    if isinstance(value, float):
        return Decimal(repr(value))
    return value


def _assert_value(expected, actual):
    expected = _expected_value(expected)
    assert type(actual) is type(expected), (expected, actual)
    assert actual == expected


def _assert_parameters(expected, actual):
    assert [name for name, _ in expected] == [name for name, _ in actual]
    for (_, want), (_, got) in zip(expected, actual):
        _assert_value(want, got)


def _assert_item(expected, item):
    _assert_value(expected[0], item.value)
    _assert_parameters(expected[1], item.parameters)


def _assert_member(expected, member):
    if isinstance(expected[0], list):
        assert member.is_inner_list
        assert len(expected[0]) == len(member.items)
        for want, got in zip(expected[0], member.items):
            _assert_item(want, got)
        _assert_parameters(expected[1], member.parameters)
    else:
        assert not member.is_inner_list
        _assert_item(expected, member.item)


def _parse(header_type, raw):
    if header_type == "dictionary":
        return parse_dictionary(raw)
    return parse_item(raw)


@pytest.mark.parametrize(
    "header_type,raw,expected,canonical,bucket", CASES)
def test_conformance(header_type, raw, expected, canonical, bucket):
    parsed = _parse(header_type, raw)
    if bucket in (MUST_FAIL, UNSUPPORTED):
        assert parsed is None
        return
    if bucket == CAN_FAIL and parsed is None:
        return
    assert parsed is not None
    if header_type == "dictionary":
        assert [key for key, _ in expected] == list(parsed.keys())
        for key, want in expected:
            _assert_member(want, parsed[key])
    else:
        _assert_item(expected, parsed)


@pytest.mark.parametrize(
    "header_type,raw,expected,canonical,bucket", CASES)
def test_parsed_cases_serialize_to_the_strict_form(
        header_type, raw, expected, canonical, bucket):
    parsed = _parse(header_type, raw)
    if parsed is None:
        return
    assert serialize(parsed) == canonical


def test_the_suite_is_applied():
    buckets = [case.values[4] for case in CASES]
    assert buckets.count(MUST_FAIL) > 0
    assert buckets.count(MUST_PARSE) > 0
    respelled = sum(
        1 for case in CASES
        if case.values[1] != case.values[3] and
        _parse(case.values[0], case.values[1]) is not None)
    assert respelled >= 20


@pytest.mark.parametrize("text", [
    ",",
    ",sig1=1",
    "sig1=1,",
    'sig1="unterminated',
    "sig1=:AQID",
    "sig1=1;x=@",
    'sig1=("@authority"',
    "1=2",
    "sig1=",
    'sig1=("' + "".join(
        'abc019 ;=,():@\\|'[(i * 7 + 3) % 16] for i in range(4096)),
    "sig1=:AQ ID:",
    "sig1=:A:",
])
def test_junk_is_refused_rather_than_raised(text):
    assert parse_dictionary(text) is None


def test_empty_field_value_is_an_empty_dictionary():
    parsed = parse_dictionary("")
    assert parsed is not None
    assert len(parsed) == 0


def test_none_is_refused():
    assert parse_dictionary(None) is None
    assert parse_item(None) is None


def test_byte_sequence_without_padding_is_read():
    assert parse_item(":aGVsbG8:").value == b"hello"


def test_repeated_parameter_keeps_its_place_and_the_last_value():
    item = parse_item("a;x=1;y=2;x=3")
    assert item.parameters == [("x", 3), ("y", 2)]


def test_a_repeat_of_one_of_many_parameters_keeps_its_place():
    names = ["p%d" % i for i in range(20000)]
    text = "a=1" + "".join(";" + n + "=1" for n in names) + ";p0=2"
    member = parse_dictionary(text)["a"]
    assert [name for name, _ in member.parameters] == names
    assert member.parameters[0] == ("p0", 2)


def test_repeated_dictionary_key_keeps_its_place_and_the_last_value():
    parsed = parse_dictionary("a=1, b=2, a=3")
    assert list(parsed.keys()) == ["a", "b"]
    assert parsed["a"].item.value == 3


def test_number_limits():
    assert parse_item("999999999999999").value == 999999999999999
    assert parse_item("1000000000000000") is None
    assert parse_item("123456789012.123").value == \
        Decimal("123456789012.123")
    assert parse_item("1234567890123.1") is None
    assert parse_item("1.1234") is None
    assert parse_item("1.") is None
    assert parse_item("-") is None


def test_boolean_is_not_an_integer():
    assert parse_item("?1").value is True
    assert type(parse_item("1").value) is int


def test_raw_text_is_kept():
    parsed = parse_dictionary('sig1=("@authority" "x";key="a");created=1')
    member = parsed["sig1"]
    assert member.raw == '("@authority" "x";key="a");created=1'
    assert member.items[1].raw == '"x";key="a"'


@pytest.mark.parametrize("value,expected", [
    ("1.2345", "1.234"),
    ("1.2355", "1.236"),
    ("0.0015", "0.002"),
    ("0.0025", "0.002"),
    ("-1.2345", "-1.234"),
    ("1.200", "1.2"),
    ("2.000", "2.0"),
    ("5", "5.0"),
    ("-0.5", "-0.5"),
    ("0.0001", "0.0"),
])
def test_decimal_rounds_half_to_even_and_keeps_one_fraction_digit(
        value, expected):
    assert serialize(Item(Decimal(value))) == expected


def test_decimal_rounding_into_a_thirteenth_digit_is_refused():
    with pytest.raises(ValueError):
        serialize(Item(Decimal("999999999999.9995")))


def test_integer_limits_are_the_standards_limits():
    assert serialize(Item(999999999999999)) == "999999999999999"
    assert serialize(Item(-999999999999999)) == "-999999999999999"
    assert serialize(Item(0)) == "0"
    with pytest.raises(ValueError):
        serialize(Item(1000000000000000))


def test_string_escapes_only_backslash_and_quote():
    assert serialize(Item('he said "ok" and left a \\ behind')) == \
        '"he said \\"ok\\" and left a \\\\ behind"'
    assert serialize(Item("")) == '""'
    with pytest.raises(ValueError):
        serialize(Item("line one\nline two"))


def test_byte_sequence_keeps_its_padding():
    assert serialize(Item(b"")) == "::"
    assert serialize(Item(b"\x01")) == ":AQ==:"
    assert serialize(Item(b"\x01\x02")) == ":AQI=:"
    assert serialize(Item(b"\x01\x02\x03")) == ":AQID:"
    assert serialize(parse_item(":aGVsbG8:")) == ":aGVsbG8=:"


@pytest.mark.parametrize("encoded,expected", [
    ("", b""),
    ("AQID", b"\x01\x02\x03"),
    ("AQI=", b"\x01\x02"),
    ("AQI", b"\x01\x02"),
    ("AQ==", b"\x01"),
    ("AQ=", b"\x01"),
    ("AQ", b"\x01"),
])
def test_byte_sequence_is_read_with_or_without_its_padding(encoded, expected):
    assert parse_item(":" + encoded + ":").value == expected


@pytest.mark.parametrize("encoded", [
    "A", "A=", "A==", "A===", "=", "==", "===", "====", "AQ===", "AQ====",
    "AQI==", "AQI===", "AQID=", "AQID==", "AQID===", "AQID====", "AQ=I",
    "AQ==AQ==",
])
def test_byte_sequence_of_another_length_or_padding_is_refused(encoded):
    assert parse_item(":" + encoded + ":") is None


def test_boolean_true_parameter_is_the_bare_key():
    item = Item(Token("a"), [("b", True), ("c", False), ("d", 5)])
    assert serialize(item) == "a;b;c=?0;d=5"


def test_boolean_true_member_is_the_bare_key_but_its_value_is_true():
    parsed = parse_dictionary("a, b=?1, c;x=1")
    assert serialize(parsed) == "a, b, c;x=1"
    assert serialize(parsed["a"]) == "?1"
    assert serialize(parsed["c"]) == "?1;x=1"


def test_inner_list_spacing_is_normalized():
    parsed = parse_dictionary("a=(1  2   3); x; y=2")
    assert serialize(parsed) == "a=(1 2 3);x;y=2"
