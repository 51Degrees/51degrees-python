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
Checks a signature against a key, for the RFC 9421 algorithms the Web Bot
Auth protocol allows.
"""

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import (
    encode_dss_signature)

from .constants import (
    ALGORITHM_ECDSA_P256_SHA256,
    ALGORITHM_ED25519,
    ALGORITHM_HMAC_SHA256,
    ALGORITHM_RSA_PSS_SHA512,
    MAX_RSA_MODULUS_BITS,
    MAX_RSA_PUBLIC_EXPONENT,
    MAX_RSA_PUBLIC_EXPONENT_BYTES,
    MIN_RSA_MODULUS_BITS,
    MIN_RSA_PUBLIC_EXPONENT,
)
from .keys import base64url_decode

SUPPORTED_ALGORITHMS = (
    ALGORITHM_ED25519,
    ALGORITHM_RSA_PSS_SHA512,
    ALGORITHM_ECDSA_P256_SHA256,
)

# A key that names its own algorithm does so in the JOSE names of RFC 7518
# and RFC 8037, which are not the RFC 9421 names a signature uses.
JOSE_ALGORITHMS = {
    "EDDSA": ALGORITHM_ED25519,
    "PS512": ALGORITHM_RSA_PSS_SHA512,
    "ES256": ALGORITHM_ECDSA_P256_SHA256,
    "HS256": ALGORITHM_HMAC_SHA256,
}

ED25519_PUBLIC_KEY_BYTES = 32
P256_COORDINATE_BYTES = 32
# RFC 9421 section 3.3.1 uses a salt as long as the SHA-512 hash.
RSA_PSS_SALT_BYTES = 64


def resolve_algorithm(key, signature_algorithm):
    """!
    Settle which algorithm checks a signature, from the key and the
    signature's 'alg' parameter.

    @rtype: tuple
    @return: The algorithm name to report, and whether it is one this
    package verifies. A key and a signature that name different algorithms
    give the signature's name, not supported, because there is nothing safe
    to check with.
    """
    from_key = _from_key(key)
    from_signature = signature_algorithm.lower() \
        if signature_algorithm else None
    if from_key is not None and from_signature is not None and \
            from_key != from_signature:
        return from_signature, False
    chosen = from_signature or from_key
    if chosen is None:
        name = ""
        if key is not None:
            name = key.algorithm or key.key_type or ""
        return name, False
    return chosen, chosen in SUPPORTED_ALGORITHMS


def _from_key(key):
    if key is None:
        return None
    if key.algorithm:
        return JOSE_ALGORITHMS.get(
            key.algorithm.upper(), key.algorithm.lower())
    if key.key_type == "OKP":
        return ALGORITHM_ED25519 if key.curve == "Ed25519" \
            else (key.curve.lower() if key.curve else None)
    if key.key_type == "EC":
        # The name of a curve has a case, so a key with P-256 written in
        # another case is one that cannot be read, which the check finds.
        curve = key.curve.lower() if key.curve else None
        return ALGORITHM_ECDSA_P256_SHA256 if curve == "p-256" else curve
    if key.key_type == "oct":
        # A shared secret, which the Web Bot Auth protocol forbids.
        return ALGORITHM_HMAC_SHA256
    # An RSA key alone does not say which RSA algorithm it is for.
    return None


def verify(algorithm, key, signature_base, signature):
    """!
    Check a signature.

    @type algorithm: str
    @param algorithm: The RFC 9421 algorithm name
    @type key: JsonWebKey
    @param key: The key
    @type signature_base: bytes
    @param signature_base: What was signed
    @type signature: bytes
    @param signature: The signature
    @rtype: bool
    @return: True when the signature checks out. Anything that stops the
    check, such as a key that cannot be read, gives False.
    """
    if key is None or signature_base is None or signature is None:
        return False
    check = _CHECKS.get(algorithm)
    if check is None:
        return False
    try:
        return check(key, signature_base, signature)
    except (InvalidSignature, UnsupportedAlgorithm, ValueError, TypeError,
            OverflowError):
        return False


def _verify_ed25519(key, signature_base, signature):
    # RFC 7518 and RFC 8037 name each key type and curve with its case, so a
    # key that names no curve, or either name in another case, is not one of
    # that type.
    if key.key_type != "OKP" or key.curve != "Ed25519":
        return False
    public_bytes = base64url_decode(key.x)
    if public_bytes is None or len(public_bytes) != ED25519_PUBLIC_KEY_BYTES:
        return False
    public = ed25519.Ed25519PublicKey.from_public_bytes(public_bytes)
    public.verify(signature, signature_base)
    return True


def modulus_bits(modulus):
    """!
    The number of bits in a big-endian unsigned integer, without its leading
    zero bits.
    """
    return int.from_bytes(modulus, "big").bit_length()


def _verify_rsa_pss(key, signature_base, signature):
    if key.key_type != "RSA":
        return False
    modulus = base64url_decode(key.modulus)
    exponent = base64url_decode(key.exponent)
    # A key larger than the limit is refused before it is used, so a sender
    # cannot have the check spend its time on a huge key, and a key shorter
    # than 2048 bits counts as one that cannot be read.
    if modulus is None or exponent is None or not \
            MIN_RSA_MODULUS_BITS <= modulus_bits(modulus) <= \
            MAX_RSA_MODULUS_BITS:
        return False
    # RFC 7518 section 6.3.1.1 writes the modulus in the fewest bytes that
    # hold it, so one that starts with a zero byte cannot be read.
    if modulus[0] == 0:
        return False
    # A key whose public exponent is even or outside the limits counts as one
    # that cannot be read.
    public_exponent = int.from_bytes(exponent, "big")
    if len(exponent) > MAX_RSA_PUBLIC_EXPONENT_BYTES or \
            public_exponent % 2 == 0 or not \
            MIN_RSA_PUBLIC_EXPONENT <= public_exponent <= \
            MAX_RSA_PUBLIC_EXPONENT:
        return False
    public = rsa.RSAPublicNumbers(
        public_exponent,
        int.from_bytes(modulus, "big")).public_key()
    public.verify(
        signature,
        signature_base,
        padding.PSS(
            mgf=padding.MGF1(hashes.SHA512()),
            salt_length=RSA_PSS_SALT_BYTES),
        hashes.SHA512())
    return True


def _verify_ecdsa(key, signature_base, signature):
    if key.key_type != "EC" or key.curve != "P-256":
        return False
    x = base64url_decode(key.x)
    y = base64url_decode(key.y)
    # RFC 7518 sections 6.2.1.2 and 6.2.1.3 make each coordinate of a P-256
    # key exactly 32 bytes, so a key with any other length cannot be read.
    if x is None or y is None or len(x) != P256_COORDINATE_BYTES or \
            len(y) != P256_COORDINATE_BYTES:
        return False
    # RFC 9421 section 3.3.4 puts r and s side by side, each 32 bytes.
    if len(signature) != 2 * P256_COORDINATE_BYTES:
        return False
    public = ec.EllipticCurvePublicNumbers(
        int.from_bytes(x, "big"),
        int.from_bytes(y, "big"),
        ec.SECP256R1()).public_key()
    r = int.from_bytes(signature[:P256_COORDINATE_BYTES], "big")
    s = int.from_bytes(signature[P256_COORDINATE_BYTES:], "big")
    public.verify(
        encode_dss_signature(r, s), signature_base, ec.ECDSA(hashes.SHA256()))
    return True


_CHECKS = {
    ALGORITHM_ED25519: _verify_ed25519,
    ALGORITHM_RSA_PSS_SHA512: _verify_rsa_pss,
    ALGORITHM_ECDSA_P256_SHA256: _verify_ecdsa,
}
