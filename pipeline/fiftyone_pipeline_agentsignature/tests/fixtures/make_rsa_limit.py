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
Writes rsa_limit.json, which holds an RSA key at the largest size the
package checks, 8192 bits, and one 64 bits over it, each with an RSA-PSS
SHA-512 signature over the text "base". The private keys are made here,
used once to sign and then thrown away, so only the public keys and the
signatures are kept. Run it from this folder with
python make_rsa_limit.py
"""

import base64
import json
import os

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

SIZES_BITS = (8192, 8256)
SIGNED_TEXT = b"base"
PUBLIC_EXPONENT = 65537
# RFC 9421 section 3.3.1 uses a salt as long as the SHA-512 hash.
SALT_BYTES = 64


def encode(value):
    data = value.to_bytes((value.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def main():
    written = {"signed": SIGNED_TEXT.decode("ascii")}
    for bits in SIZES_BITS:
        private = rsa.generate_private_key(PUBLIC_EXPONENT, bits)
        numbers = private.public_key().public_numbers()
        signature = private.sign(
            SIGNED_TEXT,
            padding.PSS(mgf=padding.MGF1(hashes.SHA512()),
                        salt_length=SALT_BYTES),
            hashes.SHA512())
        written[str(bits)] = {
            "jwk": {"kty": "RSA", "n": encode(numbers.n),
                    "e": encode(numbers.e)},
            "signature": base64.b64encode(signature).decode("ascii")}
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "rsa_limit.json")
    with open(path, "w", encoding="utf-8") as file:
        json.dump(written, file, indent=1)
        file.write("\n")


if __name__ == "__main__":
    main()
