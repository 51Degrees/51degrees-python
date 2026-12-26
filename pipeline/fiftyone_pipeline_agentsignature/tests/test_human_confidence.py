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
Human Confidence, run by the derived property element after the agent
signature element, reads the IsCrawler the element set. A request that
carries a Web Bot Auth signature gives Low whatever its outcome, and one
that carries none gives what it gives with no agent signature element.
"""

import pytest

from fiftyone_pipeline_derivedproperty import DerivedPropertyElementBuilder

from fiftyone_pipeline_agentsignature import constants as c

from .signing import corrupt, sign
from .test_element import (
    SHORT_WAIT_SECONDS,
    StandIn,
    build,
    element,
    input_alone,
    is_crawler,
    no_agent_request,
    outcome,
    process,
    signature_alone,
    timeout_request,
)


def desktop_chrome():
    """
    The properties Human Confidence reads from Device Detection, with the
    values it gives a desktop Chrome whose page has run the 51Degrees
    JavaScript, in view and with no web driver, so Human Confidence gives
    High when nothing says it is a crawler.
    """
    return StandIn("device", {
        "IsCrawler": False,
        "IsHeadless": False,
        "HasWebDriver": "False",
        "IsVisible": "True",
        "BrowserReleaseYear": 2026,
        "BrowserReleaseAge": 1,
        "BrowserPreviewYear": 2026,
        "BrowserPreviewAge": 2})


def broadband():
    """The properties Human Confidence reads from IP Intelligence, for an
    address a person is likely to use."""
    return StandIn("ip", {"HumanProbability": 9,
                          "ConnectionType": "Broadband"})


def human_confidence():
    return DerivedPropertyElementBuilder() \
        .add_built_in_script("HumanConfidence").build()


def run(evidence, with_element=True, **settings):
    elements = [desktop_chrome()]
    if with_element:
        elements.append(element(**settings))
    elements += [broadband(), human_confidence()]
    return process(build(*elements), evidence)


def confidence(flowdata):
    return flowdata.get("derived").get("HumanConfidence").value()


def test_without_the_element_a_desktop_chrome_is_high():
    assert confidence(run({}, with_element=False)) == "High"


@pytest.mark.parametrize("make, settings, status", [
    pytest.param(lambda: sign().evidence(), {}, c.STATUS_VERIFIED,
                 id="verified"),
    pytest.param(lambda: corrupt(sign()).evidence(), {}, c.STATUS_INVALID,
                 id="invalid"),
    pytest.param(no_agent_request, {}, c.STATUS_UNVERIFIED, id="unverified"),
    pytest.param(timeout_request,
                 {"wait_budget_seconds": SHORT_WAIT_SECONDS},
                 c.STATUS_TIMEOUT, id="timeout"),
])
def test_a_web_bot_auth_signature_gives_low(make, settings, status):
    flowdata = run(make(), **settings)
    assert outcome(flowdata)[0] == status
    assert is_crawler(flowdata) is True
    assert confidence(flowdata) == "Low"


@pytest.mark.parametrize("make", [
    pytest.param(lambda: {}, id="no-signature"),
    pytest.param(lambda: sign(tag="other").evidence(), id="another-tag"),
    pytest.param(signature_alone, id="signature-alone"),
    pytest.param(input_alone, id="input-alone"),
    pytest.param(lambda: {"header.signature-agent":
                          'agent1="https://signature-agent.test"'},
                 id="signature-agent-alone"),
])
def test_a_request_without_one_gives_what_it_gives_without_the_element(
        make):
    flowdata = run(make())
    assert is_crawler(flowdata) is False
    assert confidence(flowdata) == confidence(
        run(make(), with_element=False)) == "High"
