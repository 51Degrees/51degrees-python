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
The requests of the parity corpus and the answers the .NET element gives,
with an HTTP client that serves key directories as the .NET program that
wrote those answers did.
"""

import json
import os

from .stub_http import HOLD_LIMIT_SECONDS, StubHttpClient

PARITY = os.path.join(
    os.path.dirname(__file__), "fixtures", "parity_agent_signature.json")

with open(PARITY, encoding="utf-8") as _file:
    PARITY_CASES = json.load(_file)

PARITY_DIRECTORY_URL = (
    "https://agent.parity.test/.well-known/"
    "http-message-signatures-directory")
PARITY_DIRECTORY = (
    '{"keys":[{"kty":"OKP","crv":"Ed25519","kid":"test-key-ed25519",'
    '"x":"JrQLj5P_89iXES9-vFgrIy29clF9CC_oPPsw3c5D0bs"}],'
    '"purpose":"parity"}')
PARITY_WAIT_SECONDS = 2


def parity_http_client(slow, timer):
    """
    A client that serves the test key's directory for agent.parity.test,
    serves it for slow-agent.parity.test only once the event slow is set,
    and answers 404 to every other address. The request waiting for the
    slow agent's directory runs out its wait budget on the timer, a
    ManualTimer, as the .NET program's request did before the directory
    came.
    """
    http = StubHttpClient()
    http.add_directory(PARITY_DIRECTORY_URL, PARITY_DIRECTORY)
    original = http.get

    def get(url, headers, timeout_seconds):
        if url.startswith("https://slow-agent.parity.test/"):
            timer.expire_next_wait()
            slow.wait(HOLD_LIMIT_SECONDS)
            return original(PARITY_DIRECTORY_URL, headers, timeout_seconds)
        return original(url, headers, timeout_seconds)

    http.get = get
    return http
