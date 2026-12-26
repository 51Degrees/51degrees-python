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
Reading the Signature, Signature-Input and Signature-Agent headers, and which
requests carry a Web Bot Auth signature.
"""

import base64

import pytest

from fiftyone_pipeline_agentsignature.constants import (
    AGENT_TYPE_CIMD,
    AGENT_TYPE_DIRECTORY,
    AGENT_TYPE_JWKS_URI,
    DIRECTORY_PATH,
)
from fiftyone_pipeline_agentsignature.signature_agent import (
    parse_signature_agent)
from fiftyone_pipeline_agentsignature.signature_input import (
    build_candidates,
    carries_web_bot_auth,
)
from fiftyone_pipeline_agentsignature.structured_field import (
    parse_dictionary)

SIGNATURE = "sig1=:" + base64.b64encode(bytes(64)).decode() + ":"
INPUT = ('sig1=("@authority" "signature-agent";key="agent1")'
         ';created=1735689600;expires=4889289600'
         ';keyid="poqkLGiymh_W0uP6PZFw-dvez3QJT5SolqXBCW38r0U"'
         ';alg="ed25519";nonce="n";tag="web-bot-auth"')


def _counts(signature, signature_input):
    parsed_input = parse_dictionary(signature_input)
    parsed_signature = parse_dictionary(signature)
    assert parsed_input is not None and parsed_signature is not None
    return carries_web_bot_auth(parsed_input, parsed_signature)


# Each case of the rule in the specification's "When a request carries a Web
# Bot Auth signature", at the level of the two parsed headers.
@pytest.mark.parametrize("signature,signature_input,expected", [
    pytest.param(SIGNATURE, INPUT, True, id="tagged inner list and bytes"),
    pytest.param(
        SIGNATURE, 'sig1=?1;tag="web-bot-auth"', False,
        id="tagged bare item is not a signature input"),
    pytest.param(
        SIGNATURE, 'sig1=("@authority");created=1;tag="web-bot-auth"', True,
        id="tagged inner list"),
    pytest.param(
        SIGNATURE, 'sig1=("@authority");created=1', False,
        id="inner list with no tag"),
    pytest.param("sig1=?1", INPUT, False, id="signature is a boolean"),
    pytest.param("sig1=abc", INPUT, False, id="signature is a token"),
    pytest.param(
        SIGNATURE, INPUT.replace("web-bot-auth", "other"), False,
        id="another tag"),
    pytest.param(
        SIGNATURE, INPUT.replace(';tag="web-bot-auth"', ""), False,
        id="no tag"),
    pytest.param(
        SIGNATURE.replace("sig1=", "sig2="), INPUT, False,
        id="tagged label not in Signature"),
    pytest.param(
        SIGNATURE + ", sig9=:AQID:", INPUT, True,
        id="a tagged pair and an extra Signature member"),
    pytest.param(
        SIGNATURE, INPUT + ', sig9=?1;tag="web-bot-auth"', True,
        id="a tagged pair and an extra bare item"),
    # RFC 9421 section 2.3 makes the tag a String, so a token is not
    # web-bot-auth.
    pytest.param(
        SIGNATURE, INPUT.replace('tag="web-bot-auth"', "tag=web-bot-auth"),
        False, id="tag written as a token"),
    pytest.param(
        SIGNATURE, INPUT.replace("web-bot-auth", "Web-Bot-Auth"), False,
        id="tag compared with its case"),
])
def test_which_signatures_are_tagged_web_bot_auth(
        signature, signature_input, expected):
    assert _counts(signature, signature_input) is expected


def test_candidate_carries_the_signature_parameters():
    candidates = build_candidates(
        parse_dictionary(INPUT), parse_dictionary(SIGNATURE))
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.label == "sig1"
    assert [c.value for c in candidate.covered_components] == \
        ["@authority", "signature-agent"]
    assert candidate.covered_components[1].get_strict_string_parameter(
        "key") == "agent1"
    assert candidate.created == 1735689600
    assert candidate.expires == 4889289600
    assert candidate.key_id == "poqkLGiymh_W0uP6PZFw-dvez3QJT5SolqXBCW38r0U"
    assert candidate.algorithm == "ed25519"
    assert candidate.nonce == "n"
    assert candidate.tag == "web-bot-auth"
    assert candidate.signature == bytes(64)
    # RFC 9421 section 2.5 puts the text after the label on the
    # '@signature-params' line, in its strict form.
    assert candidate.signature_params == INPUT[len("sig1="):]


def test_signature_params_are_the_strict_form():
    spaced = INPUT.replace(";created", "; created").replace(
        '" "', '"  "')
    candidate = build_candidates(
        parse_dictionary(spaced), parse_dictionary(SIGNATURE))[0]
    assert candidate.signature_params == INPUT[len("sig1="):]


def test_a_time_that_is_not_an_integer_is_absent():
    text = INPUT.replace("created=1735689600", "created=1735689600.5")
    candidate = build_candidates(
        parse_dictionary(text), parse_dictionary(SIGNATURE))[0]
    assert candidate.created is None
    text = INPUT.replace("expires=4889289600", 'expires="4889289600"')
    candidate = build_candidates(
        parse_dictionary(text), parse_dictionary(SIGNATURE))[0]
    assert candidate.expires is None


@pytest.mark.parametrize("signature,signature_input", [
    pytest.param(SIGNATURE + ", sig9=:AQID:", INPUT,
                 id="label only in Signature"),
    pytest.param(SIGNATURE, INPUT + ', sig9=("@authority")',
                 id="label only in Signature-Input"),
    pytest.param(SIGNATURE, 'sig1=?1;tag="web-bot-auth"',
                 id="input is not an inner list"),
    pytest.param("sig1=?1", INPUT, id="signature is not bytes"),
    pytest.param("sig1=(:AQID:)", INPUT, id="signature is an inner list"),
    pytest.param("", "", id="both empty"),
])
def test_headers_that_do_not_pair_up_give_no_candidates(
        signature, signature_input):
    assert build_candidates(
        parse_dictionary(signature_input),
        parse_dictionary(signature)) is None


def test_several_signatures_give_a_candidate_each_in_order():
    second_input = INPUT.replace("sig1=", "sig2=")
    second = SIGNATURE.replace("sig1=", "sig2=")
    candidates = build_candidates(
        parse_dictionary(INPUT + ", " + second_input),
        parse_dictionary(second + ", " + SIGNATURE))
    assert [c.label for c in candidates] == ["sig1", "sig2"]


@pytest.mark.parametrize("header,uri,agent_type", [
    ('sig1="https://signature-agent.test"',
     "https://signature-agent.test", AGENT_TYPE_DIRECTORY),
    ('sig1="https://signature-agent.test/jwks.json";type=jwks_uri',
     "https://signature-agent.test/jwks.json", AGENT_TYPE_JWKS_URI),
    ('sig1="https://signature-agent.test/card";type=cimd',
     "https://signature-agent.test/card", AGENT_TYPE_CIMD),
    ('sig1="https://signature-agent.test";type="directory"',
     "https://signature-agent.test", AGENT_TYPE_DIRECTORY),
    # The Web Bot Auth examples write a member's value as a token.
    ("sig1=https://signature-agent.test",
     "https://signature-agent.test", AGENT_TYPE_DIRECTORY),
    ("sig1=https://signature-agent.test/jwks.json;type=jwks_uri",
     "https://signature-agent.test/jwks.json", AGENT_TYPE_JWKS_URI),
])
def test_signature_agent_member_and_its_key_address(header, uri, agent_type):
    entries = parse_signature_agent(header, True)
    assert len(entries) == 1
    entry = entries[0]
    assert entry.label == "sig1"
    assert entry.value == uri
    assert entry.type == agent_type
    expected = uri + DIRECTORY_PATH \
        if agent_type == AGENT_TYPE_DIRECTORY else uri
    assert entry.key_url == expected


def test_directory_key_address_is_built_from_the_origin():
    entries = parse_signature_agent(
        'a="https://Agent.Example:443/", b="https://agent.example:8443"',
        False)
    assert entries[0].key_url == \
        "https://agent.example" + DIRECTORY_PATH
    assert entries[1].key_url == \
        "https://agent.example:8443" + DIRECTORY_PATH


def test_bare_quoted_signature_agent_is_read_when_allowed():
    entries = parse_signature_agent('"https://signature-agent.test"', True)
    assert len(entries) == 1
    assert entries[0].label == ""
    assert entries[0].type == AGENT_TYPE_DIRECTORY
    assert entries[0].key_url == "https://signature-agent.test" + \
        DIRECTORY_PATH


def test_bare_quoted_signature_agent_is_refused_when_not_allowed():
    assert parse_signature_agent(
        '"https://signature-agent.test"', False) is None


@pytest.mark.parametrize("header", [
    'sig1="https://agent.example/keys"',
    'sig1="https://agent.example/?a=1"',
    'sig1="https://agent.example/#x"',
    'sig1="https://user@agent.example/"',
    'sig1="https://agent.example?"',
])
def test_directory_member_that_is_not_a_bare_origin_is_refused(header):
    assert parse_signature_agent(header, False) is None


@pytest.mark.parametrize("header", [
    'sig1="https://agent.example"',
    'sig1="https://agent.example/"',
])
def test_directory_member_that_is_a_bare_origin_is_read(header):
    assert len(parse_signature_agent(header, False)) == 1


TYPES = ["", ";type=jwks_uri", ";type=cimd"]


@pytest.mark.parametrize("member_type", TYPES)
@pytest.mark.parametrize("host", [
    "a", "a.b", "a.", "a-", "a-.b", "a_b", "a_",
    "xn--a", "A.B", "1", "1.2.3.4", "1.2.3.4.", "1.2.3.256", "123a",
    "a" * 63, ".".join(["a" * 63] * 5), "[::1]", "[::ffff:1.2.3.4]", "a:",
    "a:0", "a:443", "a:0443", "a:65535", "[::1]:443",
])
def test_a_host_of_labels_or_an_ipv6_address_is_read(host, member_type):
    entries = parse_signature_agent(
        'sig1="https://' + host + '"' + member_type, False)
    assert entries is not None
    assert entries[0].value == "https://" + host


@pytest.mark.parametrize("member_type", TYPES)
@pytest.mark.parametrize("host", [
    "-a", "_a", "a.-b", "a._b", "-a.parity.test", "a" * 64,
    "a" * 64 + ".test", "a." + "b" * 64, ".", "a..b", "a..", ".a", "*",
    "a*b", "a%67ent", "%61", "a%00b", "a%",
    "a+b", "a~b", "a!b", "a'b", "a(b)", "a,b", "a;b", "a=b", "a$b", "a&b",
    "a|b", "a^b", "a<b", "a>b", "a{b", "a}b", "a`b", "a b", "a\\\\b",
    "a\\\"b", "[::1", "[fe80::1%25eth0]", "[fe80::1%eth0]", "[v1.a]",
    "[1.2.3.4]", "[::g]", "[]", "[::1]a", "[::1]a:443", "a:65536", "a:-1",
    "a:+1", "a: 1", "a:1a", "a:1_1",
])
def test_any_other_host_is_refused(host, member_type):
    assert parse_signature_agent(
        'sig1="https://' + host + '"' + member_type, False) is None


@pytest.mark.parametrize("member_type", TYPES[1:])
@pytest.mark.parametrize("rest", [
    "/", "/a/b.json", "/a//b", "/%7e", "/a:b@c;d=e,f", "/a!$&'()*+", "?a",
    "/a?b=/c?d", "/a?b=%2F", "/a#b/c?d", "/a#",
])
def test_an_address_rfc_3986_allows_is_read(rest, member_type):
    entries = parse_signature_agent(
        'sig1="https://a.test' + rest + '"' + member_type, False)
    assert entries is not None
    assert entries[0].key_url == "https://a.test" + rest


@pytest.mark.parametrize("member_type", TYPES[1:])
@pytest.mark.parametrize("rest", [
    "/a|b", "/%", "/%2", "/a?b=%zz", "/a#%", "/a^b", "/a`b", "/{a}",
    "/<a>", "/a\\\"b", "/[a]", "/a?[b]", "/a#b#c", "/a\\\\b", "\\\\",
])
def test_an_address_rfc_3986_does_not_allow_is_refused(rest, member_type):
    assert parse_signature_agent(
        'sig1="https://a.test' + rest + '"' + member_type, False) is None


@pytest.mark.parametrize("header", [
    '"https://a.test\\\\"',
    '"https://a..test"',
    '"https://-a.parity.test"',
    '"https://' + 'a' * 64 + '.test"',
    '"https://a<b.test"',
])
def test_a_bare_quoted_address_is_checked_as_a_member_is(header):
    assert parse_signature_agent(header, True) is None


DATA_PREFIX = "data:application/http-message-signatures-directory+json,"


@pytest.mark.parametrize("header", [
    'sig1="http://agent.example"',
    'sig1="http://agent.example/jwks.json";type="jwks_uri"',
    'sig1="http://agent.example/card.json";type="cimd"',
    'sig1="ftp://agent.example"',
    'sig1="' + DATA_PREFIX + '%7B%7D";type="jwks_uri"',
    'sig1="' + DATA_PREFIX + '%7B%7D";type="cimd"',
    'sig1="https://agent.example";type="other"',
    # The default is only for a member with no type at all.
    'sig1="https://agent.example";type=""',
    'sig1="https://agent.example";type',
    'sig1="https://agent.example";type=1',
    "sig1=agent",
    # A token is checked as a string is.
    "sig1=http://agent.example",
    "sig1=https://agent.example/keys",
    'sig1=("https://agent.example")',
    'sig1="not a url"',
    'sig1="https://"',
    "(",
])
def test_member_that_is_not_https_or_directory_data_is_refused(header):
    assert parse_signature_agent(header, False) is None


@pytest.mark.parametrize("header,accepted", [
    ('sig1="data:,%7B%7D"', False),
    ('sig1="data:text/plain,%7B%7D"', False),
    ('sig1="data:application/json,%7B%7D"', False),
    ('sig1="' + DATA_PREFIX + '%7B%7D"', True),
    ('sig1="' + DATA_PREFIX[:-1] + ';charset=utf-8,%7B%7D"', True),
    ('sig1="' + DATA_PREFIX[:-1] + 'x,%7B%7D"', False),
    ('sig1="' + DATA_PREFIX[:-1] + 'x;base64,e30="', False),
    ('sig1="' + DATA_PREFIX[:-1] + '.x;charset=utf-8,%7B%7D"', False),
])
def test_data_member_must_state_the_directory_media_type(header, accepted):
    entries = parse_signature_agent(header, False)
    assert (entries is not None) is accepted
    if accepted:
        assert entries[0].inline_directory == b"{}"
        assert entries[0].key_url is None


@pytest.mark.parametrize("payload", [
    "e30", "e30==", "e30===", "e30=====", "e31dfQ=", "e31d=", "e31d==",
    "e31d====", "====",
])
def test_base64_data_member_of_another_padding_is_refused(payload):
    assert parse_signature_agent(
        'a="data:application/http-message-signatures-directory+json;base64,'
        + payload + '"', False) is None


def test_base64_data_member_is_decoded():
    payload = base64.b64encode(b'{"keys":[]}').decode()
    entries = parse_signature_agent(
        'a="data:application/http-message-signatures-directory+json;base64,'
        + payload + '"', False)
    assert entries[0].inline_directory == b'{"keys":[]}'
