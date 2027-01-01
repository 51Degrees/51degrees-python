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
The web examples look up the address of the connection and never one from a
header the visitor can send. Each one, and the readme, says what an
application behind a proxy does in its framework, and doing that gives the
visitor's address. The pipeline is a stand-in, so these tests need no key, no
data file and no network.
"""

from pathlib import Path
from unittest import mock

import pytest
from werkzeug.middleware.proxy_fix import ProxyFix

from fiftyone_ipintelligence_examples.cloud.gettingstarted_web import (
    app as cloud)
from fiftyone_ipintelligence_examples.onpremise.gettingstarted_web import (
    app as onpremise)

README = Path(__file__).resolve().parent.parent / "readme.md"

# The line that tells Flask of one proxy.
ONE_PROXY = "app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1)"

# Addresses from the ranges kept for documentation.
PROXY = "192.0.2.1"
VISITOR = "198.51.100.7"
MADE_UP = "203.0.113.9"

WEB_EXAMPLES = pytest.mark.parametrize(
    "example", [cloud, onpremise], ids=["cloud", "onpremise"])


def address_shown(example, forwarded_for):
    """The page the example gives a request from the proxy's address with the
    X-Forwarded-For header given."""
    pipeline = mock.MagicMock()
    flowdata = pipeline.create_flowdata.return_value
    flowdata.__enter__.return_value = flowdata
    flowdata.errors = {}
    with mock.patch.object(example, "pipeline", pipeline), \
            mock.patch.object(example, "get_value", return_value=""), \
            mock.patch.object(example, "get_paid_key_note_html",
                              return_value="", create=True), \
            mock.patch.object(example, "country_dropdown",
                              return_value="", create=True):
        response = example.app.test_client().get(
            "/", headers={"X-Forwarded-For": forwarded_for},
            environ_base={"REMOTE_ADDR": PROXY})
    assert response.status_code == 200
    return response.get_data(as_text=True)


@WEB_EXAMPLES
def test_the_example_says_what_to_do_behind_a_proxy(example):
    assert ONE_PROXY in Path(example.__file__).read_text(encoding="utf-8")


def test_the_readme_says_what_to_do_behind_a_proxy():
    assert ONE_PROXY in README.read_text(encoding="utf-8")


@WEB_EXAMPLES
def test_the_header_is_not_read_as_the_example_is(example):
    assert f"IP address: {PROXY}<" in address_shown(example, VISITOR)


@WEB_EXAMPLES
def test_one_proxy_gives_the_address_that_proxy_added(example):
    # The visitor sent an address of its own, and the proxy added the one it
    # was called from after it.
    with mock.patch.object(example.app, "wsgi_app",
                           ProxyFix(example.app.wsgi_app, x_for=1)):
        page = address_shown(example, f"{MADE_UP}, {VISITOR}")
    assert f"IP address: {VISITOR}<" in page
