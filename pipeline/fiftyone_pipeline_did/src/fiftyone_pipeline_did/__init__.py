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

"""Strongly typed reader and cloud client for the 51Did (51Degrees
Identifier) value.

:class:`~fiftyone_pipeline_did.fod_id.FodId` parses a 51Did from its base64
OWID form in either alphabet, exposes a typed accessor for every field it
carries (the identifier :class:`~fiftyone_pipeline_did.id_type.IdType`, the
:class:`~fiftyone_pipeline_did.usage.Usage` it was created for and whether
that usage is indirect, the License Id, the match key and
the address of the terms document it was created under),
and delegates OWID-level concerns to the wrapped envelope. The raw bytes
and offsets behind those accessors are not part of this surface, which is
specified at
https://github.com/51Degrees/specifications/blob/main/did-specification/package-surface.md
and the layout it reads at
https://github.com/51Degrees/specifications/blob/main/did-specification/identifier-layout.md
``FodId.try_from_base64`` and
``FodId.try_from_byte_array`` read external data without raising and answer
with a :class:`~fiftyone_pipeline_did.fod_id.FodIdParseResult` naming the
:class:`~fiftyone_pipeline_did.fod_id.FodIdParseStatus` either way. Parsing
never checks the signature. Compare 51Dids by their match key
(``match_key``), never by their envelopes.

:class:`~fiftyone_pipeline_did.did_client.DidClient` handles every
manipulation of a 51Did a server needs against the 51Degrees cloud: the
signing public keys and the key in force when an identifier was created,
offline and cloud signature verification, and redeeming a sealed creator
context result with the licence key into a typed
:class:`~fiftyone_pipeline_did.did_client.RedeemResult`, with its
:class:`~fiftyone_pipeline_did.did_client.RedeemStatus` and the
:class:`~fiftyone_pipeline_did.did_client.HumanConfidenceValue` the 51Did
carries. Every method
that reaches the cloud is a coroutine, awaited on the server's event loop.

:class:`~fiftyone_pipeline_did.human_confidence_client.HumanConfidenceClient`
redeems a sealed Human Confidence result outside a Pipeline in the same
way, into a typed
:class:`~fiftyone_pipeline_did.human_confidence_client.HumanConfidenceRedeemResult`
with the same :class:`~fiftyone_pipeline_did.did_client.RedeemStatus`.
"""

from .did_client import (
    DEFAULT_ENDPOINT,
    CloudVerification,
    ContextResult,
    DidArgumentError,
    DidClient,
    DidClientError,
    DidNotSupportedError,
    FactorResult,
    HumanConfidenceValue,
    NO_HUMAN_CONFIDENCE_REASON,
    PublicKeyEntry,
    RedeemResult,
    RedeemStatus,
    SignatureCheck,
    SignatureReason,
    SignatureResult,
)
from .human_confidence_client import (
    HumanConfidenceClient,
    HumanConfidenceRedeemResult,
    HumanConfidenceSource,
)
# The OWID library is carried inside this package as the private module
# _owid, because it cannot be installed from a package registry (see the
# package readme). The envelope type, the error type and the signature
# status vocabulary are re-exported here so that callers have supported
# names for the OWID types the public API refers to, as the private module
# itself is not part of that API.
from ._owid import Owid, OwidError, SignatureStatus
from .fod_id import DATE_EPOCH, FodId, FodIdParseResult, FodIdParseStatus
from .id_type import IdType
from .usage import Usage

__all__ = [
    "FodId",
    "FodIdParseResult",
    "FodIdParseStatus",
    "IdType",
    "Usage",
    "DATE_EPOCH",
    "DidClient",
    "RedeemResult",
    "RedeemStatus",
    "HumanConfidenceValue",
    "NO_HUMAN_CONFIDENCE_REASON",
    "PublicKeyEntry",
    "SignatureCheck",
    "CloudVerification",
    "ContextResult",
    "SignatureResult",
    "FactorResult",
    "SignatureReason",
    "DidClientError",
    "DidArgumentError",
    "DidNotSupportedError",
    "DEFAULT_ENDPOINT",
    "HumanConfidenceClient",
    "HumanConfidenceRedeemResult",
    "HumanConfidenceSource",
    "Owid",
    "OwidError",
    "SignatureStatus",
]
