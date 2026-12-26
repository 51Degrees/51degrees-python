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


## @example agent_signature.py
#
# This example adds the agent signature element to a pipeline. An automated
# agent, such as a search crawler or an assistant fetching a page for a
# person, can sign its requests under the IETF Web Bot Auth protocol, with
# an HTTP Message Signature (RFC 9421) and a key it publishes in a key
# directory. The element checks the signature and reports what it proves.
#
# A request that carries a Web Bot Auth signature says it comes from an
# automated agent, whether or not the signature checks out, so the element
# also sets IsCrawler to true in Device Detection's data. Elements after it,
# such as one working out Human Confidence, then read that value.
#
# You will learn:
#
# 1. How to add the element to a pipeline after Device Detection
# 2. What the element reports for a request with no signature, a signature
#    that checks out, one that does not, and one made for another purpose
# 3. When the element sets IsCrawler
#
# The example signs its own requests with a key it creates, and serves that
# key's directory from memory in place of the agent's web site, so it needs
# no data file, no key and no network. In place of Device Detection it uses
# a small flow element that says each request is not a crawler's, as Device
# Detection does for the desktop browser these requests claim to come from.
# In your own pipeline, add the element after the Device Detection engine.
#
# This example is available in full on [GitHub](https://github.com/51Degrees/51degrees-python/blob/main/pipeline/fiftyone_pipeline_agentsignature/examples/agent_signature.py).
#
# Run it from any folder, once fiftyone_pipeline_core and
# fiftyone_pipeline_agentsignature are installed, for example from the
# pipeline folder with
# ```
# python fiftyone_pipeline_agentsignature/examples/agent_signature.py
# ```
#
# Expected output, before the Find out more section:
# ```
# Request                     AgentSignature  Reason             IsCrawler
# No signature                Absent          NoSignature        False
# Signed by the agent         Verified        Verified           True
# Signature changed on route  Invalid         SignatureMismatch  True
# Signed for another purpose  Invalid         TagMismatch        False
# ```

import base64
import hashlib
import json
import time

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

from fiftyone_pipeline_core.aspectproperty_value import AspectPropertyValue
from fiftyone_pipeline_core.elementdata_dictionary import \
    ElementDataDictionary
from fiftyone_pipeline_core.flowelement import FlowElement
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder

from fiftyone_pipeline_agentsignature import (
    AgentSignatureElement, HttpResponse)

FIND_OUT_MORE = [
    ("Pipeline API documentation",
     "https://51degrees.com/documentation/_pipeline_api__concepts__pipeline_basics.html?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_agentsignature-examples-agent_signature.py&utm_term=find-out-more-documentation"),
    ("Build your own",
     "https://51degrees.com/build-your-own?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_agentsignature-examples-agent_signature.py&utm_term=find-out-more-build-your-own"),
    ("Contact us",
     "https://51degrees.com/contact-us?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_agentsignature-examples-agent_signature.py&utm_term=find-out-more-contact"),
    ("HTTP Message Signatures, RFC 9421",
     "https://www.rfc-editor.org/rfc/rfc9421"),
    ("Pipeline API for Python",
     "https://github.com/51Degrees/51degrees-python/tree/main/pipeline"),
    ("Agent signature element specification",
     "https://github.com/51Degrees/specifications/blob/main/pipeline-specification/pipeline-elements/agent-signature-element.md"),
]

# The agent's web site, which publishes its key directory, and the site the
# requests go to.
AGENT = "https://agent.example"
DIRECTORY_URL = AGENT + "/.well-known/http-message-signatures-directory"
DIRECTORY_MEDIA_TYPE = "application/http-message-signatures-directory+json"
SITE = "www.example.com"

# How long each signature is valid for.
SIGNATURE_LIFETIME_SECONDS = 60

DESKTOP_CHROME = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36")


def b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


class Agent:
    """An agent with an Ed25519 key, which signs requests as the Web Bot
    Auth protocol says."""

    def __init__(self):
        self.key = ed25519.Ed25519PrivateKey.generate()
        public = self.key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        self.jwk = {"kty": "OKP", "crv": "Ed25519", "x": b64url(public)}
        # The key id is the key's RFC 7638 thumbprint.
        self.key_id = b64url(hashlib.sha256(json.dumps(
            self.jwk, sort_keys=True, separators=(",", ":"))
            .encode("ascii")).digest())

    def directory(self):
        return json.dumps({"keys": [self.jwk]})

    def sign(self, tag="web-bot-auth"):
        """The evidence of a request to SITE that this agent signed."""
        created = int(time.time())
        params = ('("@authority" "signature-agent";key="agent1");'
                  'created={};expires={};keyid="{}";alg="ed25519";'
                  'tag="{}"').format(
            created, created + SIGNATURE_LIFETIME_SECONDS, self.key_id, tag)
        base = ('"@authority": {}\n'
                '"signature-agent";key="agent1": "{}"\n'
                '"@signature-params": {}').format(SITE, AGENT, params)
        signature = self.key.sign(base.encode("ascii"))
        return {
            "header.user-agent": DESKTOP_CHROME,
            "header.host": SITE,
            "header.protocol": "https",
            "header.signature": "sig1=:" +
            base64.b64encode(signature).decode("ascii") + ":",
            "header.signature-input": "sig1=" + params,
            "header.signature-agent": 'agent1="' + AGENT + '"',
        }


class Directories:
    """Serves the agent's key directory from memory, in place of fetching
    it from the agent's web site."""

    def __init__(self, agent):
        self.body = agent.directory().encode("utf-8")

    def get(self, url, headers, timeout_seconds):
        if url != DIRECTORY_URL:
            return HttpResponse(404, url, {}, None, iter(()))
        return HttpResponse(
            200, url, {"content-type": DIRECTORY_MEDIA_TYPE}, len(self.body),
            iter((self.body,)))


class DeviceDetection(FlowElement):
    """Stands in for Device Detection, saying each request is not a
    crawler's, as Device Detection does for a desktop Chrome."""

    def __init__(self):
        super(DeviceDetection, self).__init__()
        self.datakey = "device"
        self.properties = {"iscrawler": {"name": "IsCrawler", "type": "bool"}}

    def process_internal(self, flowdata):
        flowdata.set_element_data(ElementDataDictionary(self, {
            "IsCrawler": AspectPropertyValue(value=False)}))


def changed_on_route(evidence):
    """The same request with its signature changed, as by something between
    the agent and the site."""
    signature = evidence["header.signature"]
    data = bytearray(base64.b64decode(signature[6:-1]))
    data[0] ^= 0x01
    return dict(evidence, **{"header.signature": "sig1=:" +
                             base64.b64encode(bytes(data)).decode("ascii") +
                             ":"})


def requests(agent):
    signed = agent.sign()
    return [
        ("No signature", {"header.user-agent": DESKTOP_CHROME,
                          "header.host": SITE}),
        ("Signed by the agent", signed),
        ("Signature changed on route", changed_on_route(signed)),
        ("Signed for another purpose", agent.sign(tag="other-purpose")),
    ]


def print_find_out_more():
    print("=" * 79)
    print("Find out more:")
    for label, url in FIND_OUT_MORE:
        print(f"\t{label}: {url}")


def main():
    agent = Agent()
    pipeline = PipelineBuilder() \
        .add(DeviceDetection()) \
        .add(AgentSignatureElement(http_client=Directories(agent))) \
        .build()
    rows = [("Request", "AgentSignature", "Reason", "IsCrawler")]
    with pipeline:
        for name, evidence in requests(agent):
            with pipeline.create_flowdata() as flowdata:
                flowdata.evidence.add_from_dict(evidence)
                flowdata.process()
                signature = flowdata.get("agent-signature")
                rows.append((
                    name,
                    signature.get("AgentSignature").value(),
                    signature.get("AgentSignatureReason").value(),
                    str(flowdata.device.get("IsCrawler").value())))
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    for row in rows:
        print("  ".join(cell.ljust(width)
                        for cell, width in zip(row, widths)).rstrip())
    print()
    print_find_out_more()


if __name__ == "__main__":
    main()
