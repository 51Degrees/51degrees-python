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

"""The Human Confidence class library.

:class:`HumanConfidenceClient` redeems a sealed Human Confidence result
outside a Pipeline, as :class:`~fiftyone_pipeline_did.DidClient` redeems a
sealed creator context result, and gives a typed
:class:`HumanConfidenceRedeemResult`. It sends the request and reads the
Redemption outcome the way the 51Did client does, with the same
:class:`~fiftyone_pipeline_did.RedeemStatus`, the same errors and the same
transport. See
https://github.com/51Degrees/specifications/blob/271ef886c4226a7de9f4cb85fb65b75007e559fa/pipeline-specification/features/human-confidence.md#the-human-confidence-class-library

A server that uses a Pipeline doesn't need this, as the Cloud Request
Engine redeems a sealed result in its own call.
"""

from __future__ import annotations

import urllib.parse
import urllib.request
from datetime import datetime
from enum import Enum
from typing import Any, Dict, Optional

from ._hidden_text import HiddenValues, license_keys as _license_keys
from .did_client import (
    DEFAULT_ENDPOINT,
    DEFAULT_TIMEOUT,
    USER_AGENT,
    HumanConfidenceValue,
    RedeemStatus,
    _endpoint_from_environment,
    _form_body,
    _redeem_error,
    _send,
    _status_of,
    _hide_in_answer,
    _try_parse_json,
    parse_iso8601,
)


class HumanConfidenceSource(str, Enum):
    """How HumanConfidence was worked out, as the remote server reports it
    in the ``humanConfidenceSource`` field of a sealed result that
    redeemed."""

    #: From the visitor's request alone.
    PASSIVE = "Passive"
    #: From the answers to the 51Degrees browser tests as well.
    ACTIVE = "Active"


# The values HumanConfidence has once a sealed result redeems.
_REDEEMED_VALUES = (HumanConfidenceValue.HIGH, HumanConfidenceValue.MEDIUM,
                    HumanConfidenceValue.LOW)


class HumanConfidenceRedeemResult:
    """The typed answer to a redemption at ``hc/redeem``, with the raw
    status and body kept for logging."""

    def __init__(self, status_code: int, raw: str,
                 parsed: Dict[str, Any]) -> None:
        """Reads ``parsed`` as given. :meth:`from_response` is the way to
        read a response, as it applies what the HTTP status means."""
        #: The HTTP status the remote server answered with, 200 or 503.
        self.status_code = status_code
        #: The response body as received, with ``(hidden)`` for the License
        #: Key, and for the sealed result and the transaction in its
        #: ``humanConfidenceNullReason``.
        self.raw = raw
        status = parsed.get("status")
        status = status if isinstance(status, str) else ""
        #: The ``status`` string exactly as sent, or ``""`` where none was.
        self.status_raw = status
        word = parsed.get("humanConfidence")
        value = _value_of(word)
        source = _source_of(parsed.get("humanConfidenceSource"))
        #: The Redemption outcome, one of :class:`RedeemStatus`. A word this
        #: package does not know reads as :attr:`RedeemStatus.UNREADABLE`,
        #: and so does ``success`` where ``humanConfidence`` is not High,
        #: Medium or Low, or ``humanConfidenceSource`` is not Passive or
        #: Active. Where the outcome is not SUCCESS the value is MEDIUM and
        #: the source is ``None``.
        self.status = _status_of(status, "")
        if self.status is RedeemStatus.SUCCESS and \
                (value is None or source is None):
            self.status = RedeemStatus.UNREADABLE
        success = self.status is RedeemStatus.SUCCESS
        #: The ``humanConfidence`` string exactly as sent, or ``None``.
        self.human_confidence_raw: Optional[str] = \
            word if isinstance(word, str) else None
        #: HumanConfidence, being HIGH, MEDIUM or LOW of
        #: :class:`HumanConfidenceValue`.
        self.human_confidence = value if success \
            else HumanConfidenceValue.MEDIUM
        #: HumanConfidenceSource, one of :class:`HumanConfidenceSource`.
        self.human_confidence_source: Optional[HumanConfidenceSource] = \
            source if success else None
        verified_at = parsed.get("verifiedAt")
        #: When the check was made, on the redeemed and expired outcomes.
        self.verified_at: Optional[datetime] = None
        if isinstance(verified_at, str):
            try:
                self.verified_at = parse_iso8601(verified_at)
            except ValueError:
                self.verified_at = None
        seconds = parsed.get("secondsSinceVerified")
        #: Whole seconds since the check was made, on the redeemed and
        #: expired outcomes.
        self.seconds_since_verified: Optional[int] = (
            int(seconds)
            if isinstance(seconds, (int, float))
            and not isinstance(seconds, bool) else None)

    @classmethod
    def from_response(cls, status_code: int,
                      raw: str) -> "HumanConfidenceRedeemResult":
        """Builds a result from a redeem response body. A 503 is
        :attr:`RedeemStatus.UNCONFIRMED` whatever its body, and nothing
        else is read from it. A 200 body that is not a JSON object, or
        holds no ``status``, is :attr:`RedeemStatus.UNREADABLE`, and
        nothing else is read from it. Neither raises."""
        if status_code == 503:
            return cls(status_code, raw, {"status": "unconfirmed"})
        parsed = _try_parse_json(raw)
        if not isinstance(parsed, dict) or \
                not isinstance(parsed.get("status"), str):
            return cls(status_code, raw, {"status": "unreadable"})
        return cls(status_code, raw, parsed)

    def __repr__(self) -> str:
        return "HumanConfidenceRedeemResult(status_code={0}, " \
               "status={1!r})".format(self.status_code, self.status_raw)


def _value_of(word: Any) -> Optional[HumanConfidenceValue]:
    if isinstance(word, str):
        for member in _REDEEMED_VALUES:
            if member.value.lower() == word.lower():
                return member
    return None


def _source_of(word: Any) -> Optional[HumanConfidenceSource]:
    if isinstance(word, str):
        for member in HumanConfidenceSource:
            if member.value.lower() == word.lower():
                return member
    return None


class HumanConfidenceClient:
    """Redeems a sealed Human Confidence result with one POST to
    ``hc/redeem``, outside a Pipeline.

    :param license_key: the License Key of the account the sealed result
        was made for. Required. Sent only in the form body.
    :param endpoint: the API base including the ``/api/v4/`` segment.
        Defaults to the ``_51DEGREES_CLOUD_ENDPOINT`` environment variable,
        then to the public cloud. A value without a trailing slash gains
        one.
    :param transport: the HTTP transport, as
        :class:`~fiftyone_pipeline_did.DidClient` takes it.
    :param timeout: seconds the default transport waits.
    """

    def __init__(self, license_key: str, endpoint: Optional[str] = None,
                 transport: Optional[Any] = None,
                 timeout: float = DEFAULT_TIMEOUT) -> None:
        if not isinstance(license_key, str) or license_key.strip() == "":
            raise ValueError("license_key is required")
        self._license_key = license_key
        base = endpoint or _endpoint_from_environment() or \
            DEFAULT_ENDPOINT
        self._endpoint = base.rstrip("/") + "/"
        self._transport = transport
        self._timeout = timeout

    @property
    def endpoint(self) -> str:
        """The API base the request is built on."""
        return self._endpoint

    async def redeem(self, sealed_result: str,
                     transaction: Optional[str] = None) \
            -> HumanConfidenceRedeemResult:
        """Redeems the sealed result, with one request that is never
        repeated, because a sealed result redeems once.

        The sealed result, the transaction and the License Key travel in
        the body of a POST to ``hc/redeem``, as ``sealedResult``,
        ``transaction`` and ``license``, and nothing goes in the URL.

        :param sealed_result: the sealed result exactly as the page sent
            it.
        :param transaction: the transaction the page was given, sent
            exactly as given. ``None`` sends an empty one.
        :raises DidArgumentError: where the remote server refused an input
            (HTTP 400), with its message.
        :raises DidNotSupportedError: where the remote server does not
            offer the redemption (HTTP 404).
        :raises DidClientError: on any other status, a redirect included.
        :raises OSError: where the request did not complete.

        No error holds the sealed result, the License Key or the
        transaction."""
        sealed_text = sealed_result if isinstance(sealed_result, str) else ""
        transaction_text = (
            transaction if isinstance(transaction, str) else "")
        form = [
            ("sealedResult", sealed_text),
            ("transaction", transaction_text),
            ("license", self._license_key),
        ]
        url = self._endpoint + "hc/redeem"
        license_keys = _license_keys(self._license_key)
        hidden = HiddenValues(license_keys, (sealed_text, transaction_text))
        status, body = await _send(
            self._transport, self._timeout,
            urllib.request.Request(
                url,
                data=_form_body(form, hidden),
                headers={
                    "User-Agent": USER_AGENT,
                    "Content-Type": "application/x-www-form-urlencoded",
                },
                method="POST"),
            hidden)
        if status in (200, 503):
            return HumanConfidenceRedeemResult.from_response(
                status, _hide_in_answer(body, license_keys, hidden))
        raise _redeem_error(status, body, url, hidden,
                            "Human Confidence redemption")
