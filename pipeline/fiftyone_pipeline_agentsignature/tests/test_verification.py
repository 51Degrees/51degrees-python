# *********************************************************************
# This Original Work is copyright of 51 Degrees Mobile Experts Limited.
# Copyright 2027 51 Degrees Mobile Experts Limited, Davidson House,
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
The signature base of RFC 9421 section 2.5, the keys a directory holds, and
the check of a signature against a key.
"""

import base64
import json
import os

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa

from fiftyone_pipeline_agentsignature.constants import (
    MAX_SIGNATURE_BASE_BYTES)
from fiftyone_pipeline_agentsignature.keys import (
    JsonWebKey,
    KeyDirectory,
    base64url_decode,
    canonical_json,
    compute_thumbprint,
)
from fiftyone_pipeline_agentsignature.signature_base import (
    build_authority,
    build_signature_base,
    has_repeated_identifier,
)
from fiftyone_pipeline_agentsignature.structured_field import (
    parse_dictionary,
    parse_item,
)
from fiftyone_pipeline_agentsignature.verifier import (
    modulus_bits,
    resolve_algorithm,
    verify,
)

from .signing import (
    ED25519_TEST_KEY,
    ED25519_THUMBPRINT,
    b64url_decode,
    b64url_encode,
    public_part,
    rsa_jwk,
    rsa_private_key,
    sign_bytes,
)

FIXTURE = os.path.join(
    os.path.dirname(__file__), "fixtures", "rfc9421_appendix_b.json")

with open(FIXTURE, encoding="utf-8") as _file:
    APPENDIX_B = json.load(_file)

EC_THUMBPRINT = "ydQXMtvbsOsZyFir-Y7A8t7fKEM1gbKPvyFkdpu4fvI"
EC_CANONICAL_JSON = (
    '{"crv":"P-256","kty":"EC",'
    '"x":"qIVYZVLCrPZHGHjP17CTW0_-D9Lfw0EkjqF7xB4FivA",'
    '"y":"Mc4nN9LTDOBhfoUeg8Ye9WedFRhnZXZJA12Qp0zZ6F0"}')
RSA_THUMBPRINT = "oD0HwocPBSfpNy5W3bpJeyFGY_IQ_YpqxSjQ3Yd-CLA"


def _vector(section):
    return next(v for v in APPENDIX_B if v["section"] == section)


def _member(vector):
    member = parse_dictionary(vector["signature_input_header"])[
        vector["label"]]
    assert member.is_inner_list
    return member


def _signature(vector):
    member = parse_dictionary(vector["signature_header"])[vector["label"]]
    return member.item.value


def _key(vector):
    key = JsonWebKey.parse(vector["key"])
    assert key is not None
    return key


SECTIONS = [pytest.param(v, id=v["section"]) for v in APPENDIX_B]
SUPPORTED = [pytest.param(v, id=v["section"])
             for v in APPENDIX_B if v["supported"]]


def test_all_six_examples_are_present():
    assert [v["section"] for v in APPENDIX_B] == [
        "B.2.1", "B.2.2", "B.2.3", "B.2.4", "B.2.5", "B.2.6"]


@pytest.mark.parametrize("vector", SECTIONS)
def test_signature_base_is_the_text_the_appendix_prints(vector):
    member = _member(vector)
    printed = {c["identifier"]: c["value"] for c in vector["components"]}
    asked = []

    def resolve(name, component):
        asked.append(component.raw)
        return printed.get(component.raw)

    text, too_large = build_signature_base(
        member.items, member.raw, resolve)
    assert not too_large
    assert text == vector["signature_base"]
    assert asked == [c["identifier"] for c in vector["components"]]


@pytest.mark.parametrize("vector", SECTIONS)
def test_signature_params_text_is_kept_exactly(vector):
    assert _member(vector).raw == vector["signature_params"]


@pytest.mark.parametrize("vector", SUPPORTED)
def test_printed_signature_verifies(vector):
    assert verify(
        vector["algorithm"],
        _key(vector),
        vector["signature_base"].encode("ascii"),
        _signature(vector))


@pytest.mark.parametrize("vector", SUPPORTED)
def test_changed_signature_does_not_verify(vector):
    signature = bytearray(_signature(vector))
    signature[-1] ^= 0x01
    assert not verify(
        vector["algorithm"],
        _key(vector),
        vector["signature_base"].encode("ascii"),
        bytes(signature))


@pytest.mark.parametrize("vector", SUPPORTED)
def test_changed_signature_base_does_not_verify(vector):
    base = bytearray(vector["signature_base"].encode("ascii"))
    base[-1] = ord("y") if base[-1] == ord("x") else ord("x")
    assert not verify(
        vector["algorithm"], _key(vector), bytes(base), _signature(vector))


@pytest.mark.parametrize("section,algorithm,name,supported", [
    ("B.2.4", None, "ecdsa-p256-sha256", True),
    ("B.2.6", None, "ed25519", True),
    ("B.2.1", "rsa-pss-sha512", "rsa-pss-sha512", True),
    ("B.2.1", None, "RSA", False),
    ("B.2.5", None, "hmac-sha256", False),
    ("B.2.6", "ED25519", "ed25519", True),
    ("B.2.6", "rsa-pss-sha512", "rsa-pss-sha512", False),
])
def test_algorithm_is_settled_from_the_key_and_the_signature(
        section, algorithm, name, supported):
    assert resolve_algorithm(_key(_vector(section)), algorithm) == \
        (name, supported)


@pytest.mark.parametrize("jose,name", [
    ("EdDSA", "ed25519"),
    ("PS512", "rsa-pss-sha512"),
    ("ES256", "ecdsa-p256-sha256"),
    ("HS256", "hmac-sha256"),
    ("RS256", "rs256"),
])
def test_key_algorithm_is_read_in_its_jose_name(jose, name):
    key = JsonWebKey.parse(dict(public_part(ED25519_TEST_KEY), alg=jose))
    assert resolve_algorithm(key, None)[0] == name


def test_shared_secret_signature_is_not_verified():
    vector = _vector("B.2.5")
    assert not verify(
        vector["algorithm"],
        _key(vector),
        vector["signature_base"].encode("ascii"),
        _signature(vector))


def test_the_test_key_is_the_one_the_appendix_publishes():
    private = ed25519.Ed25519PrivateKey.from_private_bytes(
        b64url_decode(ED25519_TEST_KEY["d"]))
    public = private.public_key().public_bytes_raw()
    assert b64url_encode(public) == ED25519_TEST_KEY["x"]
    assert _vector("B.2.6")["key"]["x"] == ED25519_TEST_KEY["x"]
    key = JsonWebKey.parse(public_part(ED25519_TEST_KEY))
    assert verify("ed25519", key, b"text", sign_bytes(
        ED25519_TEST_KEY, b"text"))


@pytest.mark.parametrize("key,thumbprint", [
    pytest.param(public_part(ED25519_TEST_KEY), ED25519_THUMBPRINT,
                 id="RFC 9421 B.1.4"),
    pytest.param(_vector("B.2.1")["key"], RSA_THUMBPRINT,
                 id="RFC 9421 B.1.1"),
    pytest.param(_vector("B.2.4")["key"], EC_THUMBPRINT,
                 id="RFC 9421 B.1.3"),
    pytest.param({"kty": "OKP", "crv": "Ed25519",
                  "x": "11qYAYKxCrfVS_7TyWQHOg7hcvPapiMlrwIaaPcHURo"},
                 "kPrK_qmxVWaYVA9wwBF6Iuo3vVzz7TxHCTwXBygrS4k",
                 id="RFC 8037 A.3"),
])
def test_key_gives_its_rfc_7638_thumbprint(key, thumbprint):
    parsed = JsonWebKey.parse(key)
    assert compute_thumbprint(parsed) == thumbprint
    assert parsed.thumbprint == thumbprint


def test_canonical_json_holds_the_required_members_in_order():
    assert canonical_json(JsonWebKey.parse(_vector("B.2.4")["key"])) == \
        EC_CANONICAL_JSON
    okp = JsonWebKey.parse({"kty": "OKP", "crv": "Ed25519", "x": "a",
                            "kid": "k", "alg": "EdDSA"})
    assert canonical_json(okp) == '{"crv":"Ed25519","kty":"OKP","x":"a"}'
    rsa_key = JsonWebKey.parse({"kty": "RSA", "n": "n\"", "e": "AQAB",
                                "kid": "k"})
    assert canonical_json(rsa_key) == '{"e":"AQAB","kty":"RSA","n":"n\\""}'


@pytest.mark.parametrize("key", [
    {"kty": "oct", "k": "c2VjcmV0"},
    {"kty": "OKP", "crv": "Ed25519"},
    {"kty": "EC", "crv": "P-256", "x": "a"},
    {"kty": "RSA", "n": "a"},
])
def test_key_that_cannot_be_fingerprinted_gives_no_thumbprint(key):
    parsed = JsonWebKey.parse(key)
    assert compute_thumbprint(parsed) is None
    assert parsed.thumbprint == ""


@pytest.mark.parametrize("text", [
    "{}",
    '{"keys":[]}',
    '{"keys":{}}',
    '{"keys":[1,"a"]}',
    "[]",
    '{"keys":[{"kid":"no key type"}]}',
    "not json",
    "",
    '{"keys":[{"kty":"OKP","x":NaN}]}',
])
def test_directory_without_a_key_is_refused(text):
    assert KeyDirectory.parse(text) is None


def test_directory_with_a_key_is_read():
    directory = KeyDirectory.parse(json.dumps({
        "keys": [public_part(ED25519_TEST_KEY)],
        "purpose": "testing",
        "signature_agent": "https://agent.example"}))
    assert directory.purpose == "testing"
    assert directory.signature_agent == "https://agent.example"
    assert directory.times_were_in_milliseconds is False
    assert directory.find_key(ED25519_THUMBPRINT) is directory.keys[0]
    assert directory.find_key("test-key-ed25519") is directory.keys[0]
    assert directory.find_key("other") is None
    assert directory.find_key("") is None
    assert directory.find_key(None) is None


def test_thumbprint_is_matched_before_the_key_id():
    first = dict(public_part(ED25519_TEST_KEY), kid="a")
    second = {"kty": "OKP", "crv": "Ed25519", "kid": ED25519_THUMBPRINT,
              "x": "11qYAYKxCrfVS_7TyWQHOg7hcvPapiMlrwIaaPcHURo"}
    directory = KeyDirectory.parse(json.dumps({"keys": [second, first]}))
    assert directory.find_key(ED25519_THUMBPRINT) is directory.keys[1]


def test_key_times_in_milliseconds_are_read_as_seconds():
    not_before_ms = 1743465600000
    directory = KeyDirectory.parse(json.dumps({"keys": [dict(
        public_part(ED25519_TEST_KEY), nbf=not_before_ms)]}))
    assert directory.times_were_in_milliseconds is True
    assert directory.signature_agent is None
    key = directory.keys[0]
    assert key.not_before == not_before_ms // 1000
    assert not key.is_valid_at(not_before_ms // 1000 - 1)
    assert key.is_valid_at(not_before_ms // 1000)


def test_key_validity_reads_nbf_and_exp_as_numbers_or_text():
    key = JsonWebKey.parse(dict(
        public_part(ED25519_TEST_KEY), nbf="100", exp=200.9))
    assert key.not_before == 100
    assert key.expires == 200
    assert key.is_valid_at(150)
    assert not key.is_valid_at(201)
    assert not key.is_valid_at(99)


# An RSA key at the largest size checked and one 64 bits over it, each with
# a signature that is good for it, because a signature over a larger key
# must not be checked at all. fixtures/make_rsa_limit.py made them.
with open(os.path.join(os.path.dirname(__file__), "fixtures",
                       "rsa_limit.json"), encoding="utf-8") as _file:
    RSA_LIMIT = json.load(_file)


@pytest.mark.parametrize("bits,verified", [(8192, True), (8256, False)])
def test_an_rsa_key_over_the_limit_is_not_checked(bits, verified):
    held = RSA_LIMIT[str(bits)]
    key = JsonWebKey.parse(held["jwk"])
    assert modulus_bits(b64url_decode(key.modulus)) == bits
    signed = RSA_LIMIT["signed"].encode("ascii")
    signature = base64.b64decode(held["signature"])
    # The signature is good for the key, checked here without the limit.
    rsa.RSAPublicNumbers(
        int.from_bytes(b64url_decode(key.exponent), "big"),
        int.from_bytes(b64url_decode(key.modulus), "big")).public_key() \
        .verify(signature, signed,
                padding.PSS(mgf=padding.MGF1(hashes.SHA512()),
                            salt_length=64),
                hashes.SHA512())
    assert verify("rsa-pss-sha512", key, signed, signature) is verified


# RSA-PSS with SHA-512 and a 64-byte salt cannot sign with a key of 1024
# bits, so the short key is 1536 bits.
SHORT_RSA_BITS = 1536
SHORTEST_RSA_BITS = 2048


def _rsa_jwk(private):
    numbers = private.public_key().public_numbers()

    def encode(value):
        return b64url_encode(value.to_bytes((value.bit_length() + 7) // 8,
                                            "big"))

    return {"kty": "RSA", "kid": "rsa-%d" % private.key_size,
            "n": encode(numbers.n), "e": encode(numbers.e)}


@pytest.mark.parametrize("bits,verified", [
    (SHORT_RSA_BITS, False), (SHORTEST_RSA_BITS, True)])
def test_an_rsa_key_shorter_than_2048_bits_is_not_checked(bits, verified):
    private = rsa.generate_private_key(public_exponent=65537, key_size=bits)
    signed = b"a signature base"
    signature = private.sign(
        signed, padding.PSS(mgf=padding.MGF1(hashes.SHA512()), salt_length=64),
        hashes.SHA512())
    key = JsonWebKey.parse(_rsa_jwk(private))
    assert modulus_bits(b64url_decode(key.modulus)) == bits
    assert verify("rsa-pss-sha512", key, signed, signature) is verified


@pytest.mark.parametrize("exponent,verified", [
    (3, True),
    (65537, True),
    (2 ** 31 - 1, True),
    (2 ** 31 + 1, False),
    (2 ** 32 + 1, False),
    (2 ** 2047 + 1, False),
])
def test_an_rsa_key_is_checked_when_its_exponent_is_within_the_limits(
        exponent, verified):
    private = rsa_private_key(exponent)
    signed = b"a signature base"
    signature = sign_bytes(private, signed)
    # The signature is good for the key, checked here without the limits.
    private.public_key().verify(
        signature, signed,
        padding.PSS(mgf=padding.MGF1(hashes.SHA512()), salt_length=64),
        hashes.SHA512())
    key = JsonWebKey.parse(rsa_jwk(private, "rsa"))
    assert verify("rsa-pss-sha512", key, signed, signature) is verified


@pytest.mark.parametrize("exponent,verified", [
    (b"\x01\x00\x01", True),
    (b"\x00\x01\x00\x01", True),
    (b"\x00\x00\x01\x00\x01", False),
    (b"\x01\x00\x00", False),
    (b"\x01", False),
    (b"\x00", False),
    (b"", False),
])
def test_an_rsa_exponent_is_read_by_its_bytes(exponent, verified):
    vector = _vector("B.2.1")
    key = JsonWebKey.parse(dict(vector["key"], e=b64url_encode(exponent)))
    assert verify(
        vector["algorithm"],
        key,
        vector["signature_base"].encode("ascii"),
        _signature(vector)) is verified


def test_modulus_bits_ignore_leading_zero_bytes():
    assert modulus_bits(b"\x00\x00\x01") == 1
    assert modulus_bits(b"\x00\x80\x00") == 16
    assert modulus_bits(b"\x00") == 0
    assert modulus_bits(b"") == 0


@pytest.mark.parametrize("signature", [b"", bytes(63), bytes(65)])
def test_a_signature_of_the_wrong_length_does_not_verify(signature):
    key = JsonWebKey.parse(public_part(ED25519_TEST_KEY))
    assert not verify("ed25519", key, b"text", signature)
    ec = _key(_vector("B.2.4"))
    assert not verify("ecdsa-p256-sha256", ec, b"text", signature)


@pytest.mark.parametrize("name", ["x", "y"])
def test_an_ec_coordinate_of_the_wrong_length_does_not_verify(name):
    vector = _vector("B.2.4")
    source = json.loads(vector["key"]) if isinstance(
        vector["key"], str) else dict(vector["key"])
    text = source[name]
    whole = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    assert len(whole) == 32
    # A zero byte in front leaves the number the same, and not its length.
    source[name] = base64.urlsafe_b64encode(
        b"\x00" + whole).rstrip(b"=").decode("ascii")
    key = JsonWebKey.parse(source)
    assert key is not None
    assert not verify(
        vector["algorithm"],
        key,
        vector["signature_base"].encode("ascii"),
        _signature(vector))


@pytest.mark.parametrize("section,change", [
    pytest.param("B.2.6", {"crv": None}, id="Ed25519 with no curve"),
    pytest.param("B.2.6", {"crv": "ed25519"}, id="Ed25519 curve case"),
    pytest.param("B.2.6", {"kty": "okp"}, id="Ed25519 type case"),
    pytest.param("B.2.4", {"crv": None}, id="P-256 with no curve"),
    pytest.param("B.2.4", {"crv": "p-256"}, id="P-256 curve case"),
    pytest.param("B.2.4", {"kty": "ec"}, id="P-256 type case"),
    pytest.param("B.2.1", {"kty": "rsa"}, id="RSA type case"),
])
def test_a_key_type_or_curve_not_named_as_its_rfc_does_does_not_verify(
        section, change):
    vector = _vector(section)
    source = {name: value for name, value in dict(
        vector["key"], **change).items() if value is not None}
    key = JsonWebKey.parse(source)
    assert key is not None
    assert not verify(
        vector["algorithm"],
        key,
        vector["signature_base"].encode("ascii"),
        _signature(vector))


def test_an_rsa_modulus_that_starts_with_a_zero_byte_does_not_verify():
    vector = _vector("B.2.1")
    source = dict(vector["key"], n=b64url_encode(
        b"\x00" + b64url_decode(vector["key"]["n"])))
    key = JsonWebKey.parse(source)
    assert key is not None
    assert not verify(
        vector["algorithm"],
        key,
        vector["signature_base"].encode("ascii"),
        _signature(vector))


def test_a_key_that_cannot_be_read_does_not_verify():
    key = JsonWebKey.parse({"kty": "OKP", "crv": "Ed25519", "x": "AAAA"})
    assert not verify("ed25519", key, b"text", bytes(64))
    assert not verify("unknown", key, b"text", bytes(64))
    assert not verify("ed25519", None, b"text", bytes(64))


def _item(text):
    item = parse_item(text)
    assert item is not None
    return item


PARAMS = '("a");created=1'


@pytest.mark.parametrize("over,built", [(0, True), (1, False)])
def test_base_is_built_up_to_the_limit(over, built):
    fixed = len('"a": \n"@signature-params": ') + len(PARAMS)
    value = "v" * (MAX_SIGNATURE_BASE_BYTES - fixed + over)
    text, too_large = build_signature_base(
        [_item('"a"')], PARAMS, lambda name, item: value)
    assert (text is not None) is built
    assert too_large is not built
    if built:
        assert len(text.encode("utf-8")) == MAX_SIGNATURE_BASE_BYTES


def _params_line_of(length):
    return "a" * (length - len('"@signature-params": '))


@pytest.mark.parametrize("over,built", [(0, True), (1, False)])
def test_the_parameters_alone_are_built_up_to_the_limit(over, built):
    text, too_large = build_signature_base(
        [], _params_line_of(MAX_SIGNATURE_BASE_BYTES + over),
        lambda name, item: None)
    assert (text is not None) is built
    assert too_large is not built
    if built:
        assert len(text) == MAX_SIGNATURE_BASE_BYTES


def test_a_first_component_not_resolved_decides_before_the_parameters():
    assert build_signature_base(
        [_item('"a"')], _params_line_of(MAX_SIGNATURE_BASE_BYTES + 1),
        lambda name, item: None) == (None, False)


@pytest.mark.parametrize("value", [
    "\u00e9", "\u00a0", "a\u2003", "\udce9",
    "\u00e9" * MAX_SIGNATURE_BASE_BYTES])
def test_a_value_that_is_not_ascii_builds_no_base_whatever_its_length(value):
    text, too_large = build_signature_base(
        [_item('"a"')], PARAMS, lambda name, item: value)
    assert text is None
    assert not too_large


@pytest.mark.parametrize("item", ["1", "?1", "token"])
def test_a_component_that_is_not_a_string_builds_no_base(item):
    text, too_large = build_signature_base(
        [_item(item)], "(1);created=1", lambda name, item: "value")
    assert text is None
    assert not too_large


def test_a_component_that_cannot_be_resolved_builds_no_base():
    text, too_large = build_signature_base(
        [_item('"a"')], PARAMS, lambda name, item: None)
    assert text is None
    assert not too_large


@pytest.mark.parametrize("header", [
    'sig1=("@authority" "@authority" );c=1',
    'sig1=("x";key="a" "x"; key="a");c=1',
])
def test_a_component_listed_twice_builds_no_base(header):
    member = parse_dictionary(header)["sig1"]
    assert has_repeated_identifier(member.items)
    text, _ = build_signature_base(
        member.items, member.raw, lambda name, item: "value")
    assert text is None


def test_different_components_are_not_repeats():
    member = parse_dictionary(
        'sig1=("x";key="a" "x";key="b" "x");c=1')["sig1"]
    assert not has_repeated_identifier(member.items)


@pytest.mark.parametrize("host,scheme,authority", [
    ("Example.COM", "https", "example.com"),
    ("example.com:443", "https", "example.com"),
    ("example.com:443", "http", "example.com:443"),
    ("example.com:80", "http", "example.com"),
    ("example.com:8443", "https", "example.com:8443"),
    (" example.com ", "https", "example.com"),
    ("\texample.com\t", "https", "example.com"),
    ("\u00a0Example.com", "https", "\u00a0Example.com"),
    ("\u212a.test", "https", "\u212a.test"),
    (" ", "https", None),
    ("\t ", "https", None),
    ("[::1]:443", "https", "[::1]"),
    ("example.com:", "http", "example.com"),
    ("example.com:", "https", "example.com"),
    ("[::1]:", "http", "[::1]"),
    ("[::1]:", "https", "[::1]"),
    ("example.com:80:", "http", "example.com:80:"),
    ("example.com::", "https", "example.com::"),
    ("2001:db8::", "https", "2001:db8::"),
    ("[::1]", "https", "[::1]"),
    ("", "https", None),
    (None, "https", None),
])
def test_authority_is_lower_case_without_a_default_or_empty_port(
        host, scheme, authority):
    assert build_authority(host, scheme) == authority


@pytest.mark.parametrize("text,expected", [
    ("_-8", b"\xff\xef"),
    ("_-8=", b"\xff\xef"),
    ("_w", b"\xff"),
    ("_w==", b"\xff"),
    ("AQID", b"\x01\x02\x03"),
    ("AQID=", None),
    ("AQID==", None),
    ("AQID====", None),
    ("AQI==", None),
    ("====", None),
])
def test_key_text_is_read_with_its_own_padding_or_none(text, expected):
    assert base64url_decode(text) == expected
