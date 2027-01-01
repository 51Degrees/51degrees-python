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
Signs test requests the way an agent does, with the published Ed25519 test
key of RFC 9421 Appendix B.1.4 unless a test gives another key.
"""

import base64
import json
import math

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import (
    decode_dss_signature)

# The Ed25519 test key of RFC 9421 Appendix B.1.4, as a JSON Web Key.
ED25519_TEST_KEY = {
    "kty": "OKP",
    "crv": "Ed25519",
    "kid": "test-key-ed25519",
    "d": "n4Ni-HpISpVObnQMW0wOhCKROaIKqKtW_2ZYb2p9KcU",
    "x": "JrQLj5P_89iXES9-vFgrIy29clF9CC_oPPsw3c5D0bs",
}

# The RFC 7638 thumbprint of that key, which agents use as its key id.
ED25519_THUMBPRINT = "poqkLGiymh_W0uP6PZFw-dvez3QJT5SolqXBCW38r0U"

AGENT_ORIGIN = "https://signature-agent.test"
AGENT_DIRECTORY_URL = (
    AGENT_ORIGIN + "/.well-known/http-message-signatures-directory")
DIRECTORY_MEDIA_TYPE = "application/http-message-signatures-directory+json"

# The time the default signature was made, a time inside its validity, and
# when it expires.
CREATED_SECONDS = 1735689600
NOW_SECONDS = 1735689700
EXPIRES_SECONDS = 4889289600

PUBLIC_MEMBERS = ("kty", "kid", "use", "alg", "crv", "x", "y", "n", "e")


def b64url_decode(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def b64url_encode(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def public_part(key):
    """The members of a JSON Web Key that are not private."""
    return {name: key[name] for name in PUBLIC_MEMBERS if name in key}


def directory_json(*keys, **members):
    """A key directory holding the public part of each key."""
    document = {"keys": [public_part(key) for key in keys]}
    document.update(members)
    return json.dumps(document)


def sign_bytes(key, content):
    """Sign with an OKP JSON Web Key, or a cryptography P-256 or RSA private
    key."""
    if isinstance(key, dict):
        private = ed25519.Ed25519PrivateKey.from_private_bytes(
            b64url_decode(key["d"]))
        return private.sign(content)
    if isinstance(key, ec.EllipticCurvePrivateKey):
        r, s = decode_dss_signature(key.sign(content, ec.ECDSA(
            hashes.SHA256())))
        return r.to_bytes(32, "big") + s.to_bytes(32, "big")
    return key.sign(
        content,
        padding.PSS(mgf=padding.MGF1(hashes.SHA512()), salt_length=64),
        hashes.SHA512())


def rsa_private_key(exponent, bits=2048):
    """An RSA private key with the public exponent given."""
    while True:
        made = rsa.generate_private_key(65537, bits).private_numbers()
        p, q = made.p, made.q
        order = (p - 1) * (q - 1)
        if math.gcd(exponent, order) == 1:
            break
    d = pow(exponent, -1, order)
    return rsa.RSAPrivateNumbers(
        p, q, d,
        rsa.rsa_crt_dmp1(d, p), rsa.rsa_crt_dmq1(d, q),
        rsa.rsa_crt_iqmp(p, q),
        rsa.RSAPublicNumbers(exponent, p * q)).private_key()


def rsa_jwk(private, key_id):
    """The public part of an RSA private key, as a JSON Web Key."""
    numbers = private.public_key().public_numbers()

    def encode(value):
        return b64url_encode(value.to_bytes(
            (value.bit_length() + 7) // 8, "big"))

    return {"kty": "RSA", "kid": key_id,
            "n": encode(numbers.n), "e": encode(numbers.e)}


class Signed:

    """The three headers of a signed request and the base that was signed."""

    def __init__(self, signature, signature_input, signature_agent, base):
        self.signature = signature
        self.signature_input = signature_input
        self.signature_agent = signature_agent
        self.base = base

    def evidence(self, host="example.com", scheme="https", extra=None):
        evidence = {
            "header.signature": self.signature,
            "header.signature-input": self.signature_input,
            "header.host": host,
            "header.protocol": scheme,
        }
        if self.signature_agent is not None:
            evidence["header.signature-agent"] = self.signature_agent
        if extra:
            evidence.update(extra)
        return evidence


def sign(key=None,
         label="sig1",
         host="example.com",
         agent=AGENT_ORIGIN,
         agent_label="agent1",
         agent_header_parameters="",
         agent_signed_parameters="",
         created=CREATED_SECONDS,
         expires=EXPIRES_SECONDS,
         cover_authority=True,
         key_id=ED25519_THUMBPRINT,
         algorithm="ed25519",
         tag="web-bot-auth",
         nonce=None,
         extra_components=(),
         tokens=(),
         agent_key=None):
    """
    Sign a request. extra_components is a list of identifier and value pairs
    added after the authority and the agent. created and expires may be text,
    so that a test can write a value no integer holds. tokens names the
    parameters, of keyid, alg, nonce, tag and the agent component's key, to
    write as tokens rather than strings, and "agent" writes the
    Signature-Agent member's value as a token. agent_key, when given, is the
    agent component's key parameter as written, such as ";key=1".
    """

    def written(name, text):
        return text if name in tokens else '"' + text + '"'

    key = ED25519_TEST_KEY if key is None else key
    components = []
    if cover_authority:
        components.append(('"@authority"', host.lower()))
    agent_header = None
    if agent is not None:
        quoted = agent if "agent" in tokens else '"' + agent + '"'
        signed_value = quoted + agent_signed_parameters
        if agent_label is None:
            agent_header = quoted + agent_header_parameters
            components.append(('"signature-agent"', signed_value))
        else:
            agent_header = agent_label + "=" + quoted + \
                agent_header_parameters
            components.append((
                '"signature-agent"' + (
                    agent_key if agent_key is not None
                    else ";key=" + written("key", agent_label)),
                signed_value))
    components.extend(extra_components)
    params = "(" + " ".join(name for name, _ in components) + ")"
    params += ";created=" + str(created) + ";expires=" + str(expires)
    if key_id is not None:
        params += ";keyid=" + written("keyid", key_id)
    if algorithm is not None:
        params += ";alg=" + written("alg", algorithm)
    if nonce is not None:
        params += ";nonce=" + written("nonce", nonce)
    if tag is not None:
        params += ";tag=" + written("tag", tag)
    base = "".join(name + ": " + value + "\n" for name, value in components)
    base += '"@signature-params": ' + params
    signature = sign_bytes(key, base.encode("ascii"))
    return Signed(
        label + "=:" + base64.b64encode(signature).decode("ascii") + ":",
        label + "=" + params,
        agent_header,
        base)


def corrupt(signed):
    """The same request with the first byte of its signature changed."""
    first = signed.signature.index(":")
    last = signed.signature.rindex(":")
    data = bytearray(base64.b64decode(signed.signature[first + 1:last]))
    data[0] ^= 0x01
    return Signed(
        signed.signature[:first + 1] +
        base64.b64encode(bytes(data)).decode("ascii") + ":",
        signed.signature_input,
        signed.signature_agent,
        signed.base)


def merge(*signed):
    """One request carrying the signatures of several."""
    return Signed(
        ", ".join(s.signature for s in signed),
        ", ".join(s.signature_input for s in signed),
        signed[0].signature_agent,
        signed[0].base)
