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
The agent signature element after the on-premise Device Detection engine.
A request that carries a Web Bot Auth signature has IsCrawler true in the
device data, whatever its outcome and whatever its User-Agent says, and a
request that carries none has the device data the engine gave it.

The requests are signed with the Ed25519 test key of RFC 9421 Appendix
B.1.4, and the agent's key directory comes from a stub HTTP client, so no
request leaves the test.

The free Lite data file has neither IsCrawler nor the other Device
Detection properties Human Confidence reads. With it, a request without a
Web Bot Auth signature reads IsCrawler as the engine answers it, which is
the engine's message that the property is not in the data file, and the
Human Confidence tests that need those properties are skipped.

On a free-threaded Python before 3.14 the tests are skipped, because
cryptography, which the agent signature element needs, has no wheel there.
"""

import base64
import os
import sys
import sysconfig
import threading

import pytest

# The agent signature element needs cryptography, which gives free-threaded
# wheels from Python 3.14. On an earlier free-threaded Python there is none
# to install, so these tests cannot run there.
if sysconfig.get_config_var("Py_GIL_DISABLED") and sys.version_info < (3, 14):
    pytest.skip("cryptography gives no free-threaded wheel before Python "
                "3.14, and the agent signature element needs it.",
                allow_module_level=True)

from cryptography.hazmat.primitives.asymmetric import ed25519

from fiftyone_pipeline_core.aspectproperty_value import AspectPropertyValue
from fiftyone_pipeline_core.elementdata_dictionary import \
    ElementDataDictionary
from fiftyone_pipeline_core.flowelement import FlowElement
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_engines.basic_dictionary_cache import \
    BasicDictionaryCache
from fiftyone_pipeline_derivedproperty import (
    DerivedPropertyElementBuilder, PipelineConfigurationError)
from fiftyone_pipeline_agentsignature import (
    AgentSignatureElement, HttpResponse)
from fiftyone_pipeline_agentsignature.timer import TimerHandle

from fiftyone_devicedetection_onpremise.devicedetection_onpremise import \
    DeviceDetectionOnPremise

DATA_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "cxx",
    "data", "device-detection", "51Degrees-LiteV4.1.hash")
SETTINGS = {"add_javascript_builder": False, "use_setheader_properties": False}

DESKTOP_CHROME = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36")

# The Ed25519 test key of RFC 9421 Appendix B.1.4, and its RFC 7638
# thumbprint, which agents use as the key id.
TEST_KEY_D = "n4Ni-HpISpVObnQMW0wOhCKROaIKqKtW_2ZYb2p9KcU"
TEST_KEY_X = "JrQLj5P_89iXES9-vFgrIy29clF9CC_oPPsw3c5D0bs"
TEST_KEY_ID = "poqkLGiymh_W0uP6PZFw-dvez3QJT5SolqXBCW38r0U"
CREATED_SECONDS = 1735689600
EXPIRES_SECONDS = 4889289600

AGENT = "https://signature-agent.test"
SLOW_AGENT = "https://slow-agent.test"
DIRECTORY_PATH = "/.well-known/http-message-signatures-directory"
DIRECTORY_MEDIA_TYPE = "application/http-message-signatures-directory+json"
DIRECTORY = ('{"keys":[{"kty":"OKP","crv":"Ed25519","kid":"test-key-ed25519",'
             '"x":"' + TEST_KEY_X + '"}]}')
WAIT_SECONDS = 5
SHORT_WAIT_SECONDS = 0.1
# How long anything a test holds waits before it gives up, so a test still
# ends. No test passes or fails by this time.
HOLD_LIMIT_SECONDS = 30
# How often a waiting request looks again at what it waits for.
POLL_SECONDS = 0.001

# The Device Detection properties the Human Confidence script reads.
HUMAN_CONFIDENCE_DEVICE_PROPERTIES = (
    "IsCrawler", "HasWebDriver", "IsHeadless", "IsVisible",
    "BrowserReleaseYear", "BrowserReleaseAge", "BrowserPreviewYear",
    "BrowserPreviewAge")


class Timer:
    """A timer whose time never moves. A request waits for a fetch until it
    finishes, unless the slow agent's fetch has said that the wait runs
    out, so no test waits on the clock."""

    def __init__(self):
        self.expire = threading.Event()

    @staticmethod
    def monotonic():
        return 0.0

    @staticmethod
    def call_later(seconds, callback):
        return TimerHandle(callback)

    def wait_for(self, future, seconds, stop_event=None):
        done = threading.Event()
        future.add_done_callback(lambda _: done.set())
        for _ in range(int(HOLD_LIMIT_SECONDS / POLL_SECONDS)):
            if done.is_set():
                return True
            if stop_event is not None and stop_event.is_set():
                return False
            if self.expire.is_set():
                self.expire.clear()
                return future.done()
            done.wait(POLL_SECONDS)
        return False


class Directories:
    """Serves the test key's directory, holds the slow agent's, and answers
    404 for every other address."""

    def __init__(self, timer):
        self._timer = timer

    def get(self, url, headers, timeout_seconds):
        if url == SLOW_AGENT + DIRECTORY_PATH:
            self._timer.expire.set()
            threading.Event().wait(HOLD_LIMIT_SECONDS)
        elif url != AGENT + DIRECTORY_PATH:
            return HttpResponse(404, url, {}, None, iter(()))
        body = DIRECTORY.encode("ascii")
        return HttpResponse(
            200, url, {"content-type": DIRECTORY_MEDIA_TYPE}, len(body),
            iter((body,)))


def _b64url_decode(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def signed(agent=AGENT, tag="web-bot-auth", cover_agent=True,
           prefix="header", corrupt=False):
    """The evidence of a desktop Chrome request to example.com signed as an
    agent does."""
    components = [('"@authority"', "example.com")]
    if cover_agent:
        components.append(('"signature-agent";key="agent1"',
                           '"' + agent + '"'))
    params = "(" + " ".join(name for name, _ in components) + ")"
    params += ";created={};expires={};keyid=\"{}\";alg=\"ed25519\"".format(
        CREATED_SECONDS, EXPIRES_SECONDS, TEST_KEY_ID)
    if tag is not None:
        params += ';tag="' + tag + '"'
    base = "".join(name + ": " + value + "\n" for name, value in components)
    base += '"@signature-params": ' + params
    signature = bytearray(ed25519.Ed25519PrivateKey.from_private_bytes(
        _b64url_decode(TEST_KEY_D)).sign(base.encode("ascii")))
    if corrupt:
        signature[0] ^= 0x01
    return {
        "header.user-agent": DESKTOP_CHROME,
        prefix + ".host": "example.com",
        prefix + ".protocol": "https",
        prefix + ".signature": "sig1=:" +
        base64.b64encode(bytes(signature)).decode("ascii") + ":",
        prefix + ".signature-input": "sig1=" + params,
        prefix + ".signature-agent": 'agent1="' + agent + '"',
    }


def unsigned(**headers):
    evidence = {"header.user-agent": DESKTOP_CHROME,
                "header.host": "example.com", "header.protocol": "https"}
    evidence.update(headers)
    return evidence


@pytest.fixture
def engine():
    # One engine for each test, closed when the test ends, as the check in
    # conftest.py needs.
    engine = DeviceDetectionOnPremise(
        data_file_path=DATA_FILE, licence_keys="", auto_update=False)
    yield engine
    engine.close()


def element(**settings):
    timer = settings.setdefault("timer", Timer())
    settings.setdefault("http_client", Directories(timer))
    settings.setdefault("wait_budget_seconds", WAIT_SECONDS)
    return AgentSignatureElement(**settings)


@pytest.fixture
def pipelines():
    """Builds pipelines that are closed once the test ends, leaving the
    engine open."""
    built = []

    def build(*elements):
        builder = PipelineBuilder(dict(SETTINGS, auto_close_elements=False))
        for flow_element in elements:
            builder.add(flow_element)
        pipeline = builder.build()
        built.append(pipeline)
        return pipeline

    yield build
    for pipeline in built:
        pipeline.close()


def read(pipeline, evidence, *reads):
    """Process the evidence and give what each function reads from the
    flow data, being the value or the message of the exception it raised.
    """
    with pipeline.create_flowdata() as flowdata:
        flowdata.evidence.add_from_dict(evidence)
        flowdata.process()
        assert dict(flowdata.errors) == {}
        answers = []
        for reader in reads:
            try:
                answers.append(reader(flowdata))
            except Exception as error:
                answers.append("raised: " + str(error))
        return answers


def is_crawler(flowdata):
    return flowdata.device.get("IsCrawler").value()


def browser_name(flowdata):
    return flowdata.device.browsername.value()


def status(flowdata):
    return flowdata.get("agent-signature").get("AgentSignature").value()


def reason(flowdata):
    return flowdata.get("agent-signature").get(
        "AgentSignatureReason").value()


def lacks(engine, names):
    return [n for n in names if n.lower() not in engine.properties]


def no_agent_request():
    # The agent header is sent but not covered, so there is no agent to
    # fetch a key from.
    return signed(cover_agent=False)


@pytest.mark.parametrize("make, settings, expected", [
    pytest.param(signed, {}, "Verified", id="verified"),
    pytest.param(lambda: signed(corrupt=True), {}, "Invalid", id="invalid"),
    pytest.param(no_agent_request, {}, "Unverified", id="unverified"),
    pytest.param(lambda: signed(agent=SLOW_AGENT),
                 {"wait_budget_seconds": SHORT_WAIT_SECONDS}, "Timeout",
                 id="timeout"),
])
def test_a_web_bot_auth_signature_makes_a_desktop_chrome_a_crawler(
        engine, pipelines, make, settings, expected):
    pipeline = pipelines(engine, element(**settings))
    assert read(pipeline, make(), status, is_crawler, browser_name) == [
        expected, True, "Chrome"]


@pytest.mark.parametrize("make, expected_reason", [
    pytest.param(unsigned, "NoSignature", id="no-signature"),
    pytest.param(lambda: signed(tag="other"), "TagMismatch",
                 id="another-tag"),
    pytest.param(lambda: unsigned(**{
        "header.signature": signed()["header.signature"]}),
        "Malformed", id="signature-alone"),
    pytest.param(lambda: unsigned(**{
        "header.signature-input": signed()["header.signature-input"]}),
        "Malformed", id="input-alone"),
    pytest.param(lambda: dict(signed(), **{
        "header.signature-input": "sig1=((("}), "Malformed",
        id="unreadable-header"),
    pytest.param(lambda: unsigned(**{
        "header.signature-agent": 'agent1="' + AGENT + '"'}),
        "NoSignature", id="signature-agent-alone"),
])
def test_a_request_without_one_keeps_what_device_detection_gave(
        engine, pipelines, make, expected_reason):
    alone = pipelines(engine)
    together = pipelines(engine, element())
    evidence = make()
    expected = read(alone, evidence, is_crawler, browser_name)
    assert read(together, evidence, reason, is_crawler, browser_name) == \
        [expected_reason] + expected
    if lacks(engine, ["IsCrawler"]):
        # The Lite data file has no IsCrawler, so the engine says so.
        assert expected[0].startswith("raised: Property IsCrawler not found")
    else:
        assert expected[0] is False


def test_an_unreadable_signature_agent_with_a_tagged_signature_sets_it(
        engine, pipelines):
    evidence = dict(signed(), **{"header.signature-agent": "agent1=((("})
    assert read(pipelines(engine, element()), evidence,
                status, reason, is_crawler) == ["Invalid", "Malformed", True]


def test_a_signature_under_trusted_query_keys_sets_it(engine, pipelines):
    pipeline = pipelines(engine, element(trust_forwarded_evidence=True))
    assert read(pipeline, signed(prefix="query"), status, is_crawler) == [
        "Verified", True]


def test_a_pipeline_with_no_device_detection_runs_the_element(pipelines):
    assert read(pipelines(element()), signed(), status,
                lambda flowdata: "device" in flowdata.data) == [
        "Verified", False]


def test_each_request_reads_its_own_is_crawler_value(
        engine, pipelines):
    # The engine reuses its device data from one request to the next.
    pipeline = pipelines(engine, element())
    alone = read(pipelines(engine), unsigned(), is_crawler)
    for _ in range(5):
        assert read(pipeline, signed(), is_crawler) == [True]
        assert read(pipeline, unsigned(), is_crawler) == alone


def test_the_engine_refuses_a_cache(engine):
    with pytest.raises(Exception, match="results cache"):
        engine.set_cache(BasicDictionaryCache())


def test_a_cache_assigned_to_the_engine_refuses_the_pipeline(pipelines):
    engine = DeviceDetectionOnPremise(
        data_file_path=DATA_FILE, licence_keys="", auto_update=False)
    try:
        engine.cache = BasicDictionaryCache()
        with pytest.raises(ValueError, match="DeviceDetectionOnPremise"):
            pipelines(engine, element())
    finally:
        engine.close()


def test_a_cache_assigned_once_the_pipeline_is_built_is_refused(
        engine, pipelines):
    pipeline = pipelines(engine, element())
    with pytest.raises(ValueError, match="AgentSignatureElement"):
        engine.cache = BasicDictionaryCache()
    assert not hasattr(engine, "cache")
    assert read(pipeline, signed(), is_crawler) == [True]


# Human Confidence, from the derived property element after both.

class Broadband(FlowElement):
    """IP Intelligence's answer for an address a person is likely to use,
    being what Human Confidence reads from it."""

    def __init__(self):
        super(Broadband, self).__init__()
        self.datakey = "ip"
        self.properties = {
            "humanprobability": {"name": "HumanProbability", "type": "int"},
            "connectiontype": {"name": "ConnectionType", "type": "string"}}

    def process_internal(self, flowdata):
        flowdata.set_element_data(ElementDataDictionary(self, {
            "HumanProbability": AspectPropertyValue(value=9),
            "ConnectionType": AspectPropertyValue(value="Broadband")}))


def human_confidence():
    return DerivedPropertyElementBuilder() \
        .add_built_in_script("HumanConfidence").build()


def test_human_confidence_is_refused_where_the_data_file_lacks_its_inputs(
        engine):
    missing = lacks(engine, HUMAN_CONFIDENCE_DEVICE_PROPERTIES)
    if not missing:
        pytest.skip("The data file has every property Human Confidence "
                    "reads.")
    with pytest.raises(PipelineConfigurationError) as raised:
        PipelineBuilder(dict(SETTINGS, auto_close_elements=False)) \
            .add(engine).add(element()).add(Broadband()) \
            .add(human_confidence()).build()
    assert "device.IsCrawler" in str(raised.value)


def confidence(flowdata):
    return flowdata.get("derived").get("HumanConfidence").value()


@pytest.mark.parametrize("make, low", [
    pytest.param(signed, True, id="verified"),
    pytest.param(lambda: signed(corrupt=True), True, id="invalid"),
    pytest.param(no_agent_request, True, id="unverified"),
    pytest.param(lambda: signed(agent=SLOW_AGENT), True, id="timeout"),
    pytest.param(unsigned, False, id="no-signature"),
    pytest.param(lambda: signed(tag="other"), False, id="another-tag"),
])
def test_human_confidence_reads_the_is_crawler_the_element_set(
        engine, pipelines, make, low):
    missing = lacks(engine, HUMAN_CONFIDENCE_DEVICE_PROPERTIES)
    if missing:
        pytest.skip("The data file lacks " + ", ".join(missing) + ".")
    together = pipelines(engine, element(), Broadband(), human_confidence())
    alone = pipelines(engine, Broadband(), human_confidence())
    evidence = make()
    if low:
        assert read(together, evidence, confidence) == ["Low"]
    else:
        assert read(together, evidence, confidence) == \
            read(alone, evidence, confidence)
