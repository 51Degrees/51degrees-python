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

"""!
Runs the cloud web example with the cloud service out of reach, in the two
ways a runner's network has failed: a host name that does not resolve, and
a port that refuses the connection. The page must answer 503 Service
Unavailable with the error in its body, and with no key in it, rather than
a page with no values or a bare 500. These tests need no key and no
network.
"""

import os
import socket
import urllib.parse
import warnings
from unittest import mock

import pytest

from fiftyone_ipintelligence_examples.example_utils import ExampleUtils
from fiftyone_ipintelligence_examples.cloud.gettingstarted_web import (
    app as gettingstarted_web)

# A resource key that must not appear in any answer, as it is or quoted.
RESOURCE_KEY = "a-resource-key/that+must=stay-hidden"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Answers the look-up of cloud.invalid here, as a name that doesn't
    exist, and keeps any proxy of the computer out of the tests."""
    look_up = socket.getaddrinfo

    def answer(host, *args, **kwargs):
        if host in ("cloud.invalid", b"cloud.invalid"):
            raise socket.gaierror(socket.EAI_NONAME, "no such name")
        return look_up(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", answer)
    monkeypatch.setenv("NO_PROXY", "*")


def refusing_endpoint():
    """A cloud endpoint on a port of this machine that nothing listens on,
    so a connection to it is refused."""
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    return f"http://127.0.0.1:{port}/api/v4/"


def unresolvable_endpoint():
    """A cloud endpoint whose host name never resolves, as the .invalid
    top level domain is kept for (RFC 6761 section 6.4)."""
    return "http://cloud.invalid/api/v4/"


@pytest.mark.parametrize("endpoint", [refusing_endpoint,
                                      unresolvable_endpoint],
                         ids=lambda endpoint: endpoint.__name__)
def test_an_unreachable_cloud_answers_503_with_the_error(endpoint):
    address = endpoint()
    previous = gettingstarted_web.pipeline
    with mock.patch.dict(os.environ):
        os.environ.pop(ExampleUtils.LICENSE_KEY_ENV_VAR, None)
        os.environ[ExampleUtils.CLOUD_ENDPOINT_ENV_VAR] = address
        # The engine warns that it could not ask the cloud service what the
        # key carries, and asks again when a request is processed.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            pipeline = gettingstarted_web.build_pipeline(RESOURCE_KEY)
        try:
            response = gettingstarted_web.app.test_client().get(
                "/?client-ip=8.8.8.8")
        finally:
            pipeline.close()
            gettingstarted_web.pipeline = previous
    body = response.get_data(as_text=True)

    assert response.status_code == 503, body
    assert "The cloud service could not be reached" in body
    assert response.headers.get("Cache-Control") == "private, no-cache"
    assert "ETag" not in response.headers
    for hidden in (RESOURCE_KEY, urllib.parse.quote(RESOURCE_KEY, safe="")):
        assert hidden not in body
