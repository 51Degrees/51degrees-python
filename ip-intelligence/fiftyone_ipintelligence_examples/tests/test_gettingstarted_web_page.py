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
Checks that the getting started web examples show each value on the page as
it is. The pipeline is a stand-in, so these tests need no key, no data file
and no network.
"""

from unittest import mock

import pytest

from fiftyone_ipintelligence_examples.cloud.gettingstarted_web import (
    app as cloud)
from fiftyone_ipintelligence_examples.onpremise.gettingstarted_web import (
    app as onpremise)


def page_of(example, value, query):
    """The page the example gives when every property has the value, and
    nothing failed."""
    pipeline = mock.MagicMock()
    flowdata = pipeline.create_flowdata.return_value
    flowdata.__enter__.return_value = flowdata
    flowdata.errors = {}
    with mock.patch.object(example, "pipeline", pipeline), \
            mock.patch.object(example, "get_value", return_value=value), \
            mock.patch.object(example, "get_paid_key_note_html",
                              return_value="", create=True), \
            mock.patch.object(example, "country_dropdown",
                              return_value="", create=True):
        response = example.app.test_client().get("/", query_string=query)
    assert response.status_code == 200
    return response.get_data(as_text=True)


@pytest.mark.parametrize("example", [cloud, onpremise],
                         ids=["cloud", "onpremise"])
def test_each_property_is_shown_as_it_is(example):
    page = page_of(example, "Smith & Sons", {"client-ip": "192.0.2.1"})

    assert "IP address: 192.0.2.1<" in page
    assert page.count("Smith &amp; Sons<") == 3


@pytest.mark.parametrize("example", [cloud, onpremise],
                         ids=["cloud", "onpremise"])
def test_the_address_is_shown_as_it_was_typed(example):
    page = page_of(example, "Example", {"client-ip": "192.0.2.1 & more"})

    assert "IP address: 192.0.2.1 &amp; more<" in page
