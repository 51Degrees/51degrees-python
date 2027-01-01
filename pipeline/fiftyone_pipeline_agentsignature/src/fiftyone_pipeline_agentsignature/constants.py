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
The names, values and defaults of the agent signature element.
"""

# The evidence key separator and the prefixes the element reads under.
EVIDENCE_SEPARATOR = "."
EVIDENCE_HEADER_PREFIX = "header"
EVIDENCE_QUERY_PREFIX = "query"

# The header names, without a prefix. A request that arrives directly carries
# them under 'header', and one forwarded by a caller's own pipeline under
# 'query'.
EVIDENCE_SIGNATURE_NAME = "signature"
EVIDENCE_SIGNATURE_INPUT_NAME = "signature-input"
EVIDENCE_SIGNATURE_AGENT_NAME = "signature-agent"
EVIDENCE_HOST_NAME = "host"
EVIDENCE_PROTOCOL_NAME = "protocol"

EVIDENCE_SIGNATURE_KEY = "header.signature"
EVIDENCE_SIGNATURE_INPUT_KEY = "header.signature-input"
EVIDENCE_SIGNATURE_AGENT_KEY = "header.signature-agent"
EVIDENCE_HOST_KEY = "header.host"
EVIDENCE_PROTOCOL_KEY = "header.protocol"
EVIDENCE_QUERY_SIGNATURE_KEY = "query.signature"
EVIDENCE_QUERY_SIGNATURE_INPUT_KEY = "query.signature-input"

# The request line, from which '@method', '@path', '@query' and
# '@target-uri' are rebuilt.
EVIDENCE_REQUEST_METHOD_KEY = "server.request-method"
EVIDENCE_REQUEST_PATH_KEY = "server.request-path"
EVIDENCE_REQUEST_QUERY_KEY = "server.request-query"

# How the request reached this server, from which the scheme it was made with
# is settled.
EVIDENCE_REQUEST_SCHEME_KEY = "server.request-scheme"
EVIDENCE_FORWARDED_KEY = "header.forwarded"
EVIDENCE_ORIGIN_PROTO_KEY = "header.x-origin-proto"
EVIDENCE_FORWARDED_PROTO_KEY = "header.x-forwarded-proto"

# The element data key, which the other languages share.
DEFAULT_ELEMENT_DATA_KEY = "agent-signature"

# The property names.
PROPERTY_STATUS = "agentsignature"
PROPERTY_REASON = "agentsignaturereason"
PROPERTY_AGENT = "agentsignatureagent"
PROPERTY_KEY_ID = "agentsignaturekeyid"
PROPERTY_ALGORITHM = "agentsignaturealgorithm"
PROPERTY_CREATED = "agentsignaturecreated"
PROPERTY_EXPIRES = "agentsignatureexpires"
PROPERTY_NONCE = "agentsignaturenonce"
PROPERTY_PURPOSE = "agentsignaturepurpose"
PROPERTY_NAME = "agentsignaturename"
PROPERTY_PRODUCT_TOKEN = "agentsignatureproducttoken"
PROPERTY_CARD_URL = "agentsignaturecardurl"

# The status values.
STATUS_ABSENT = "Absent"
STATUS_INVALID = "Invalid"
STATUS_UNVERIFIED = "Unverified"
STATUS_TIMEOUT = "Timeout"
STATUS_VERIFIED = "Verified"

# The reason codes.
REASON_NO_SIGNATURE = "NoSignature"
REASON_MALFORMED = "Malformed"
REASON_TAG_MISMATCH = "TagMismatch"
REASON_MISSING_PARAMETER = "MissingParameter"
REASON_EXPIRED = "Expired"
REASON_NOT_YET_VALID = "NotYetValid"
REASON_NO_AGENT = "NoAgent"
REASON_COMPONENT_UNAVAILABLE = "ComponentUnavailable"
REASON_DIRECTORY_PENDING = "DirectoryPending"
REASON_DIRECTORY_UNAVAILABLE = "DirectoryUnavailable"
REASON_UNKNOWN_KEY = "UnknownKey"
REASON_KEY_EXPIRED = "KeyExpired"
REASON_UNSUPPORTED_ALGORITHM = "UnsupportedAlgorithm"
REASON_SIGNATURE_MISMATCH = "SignatureMismatch"
REASON_BASE_TOO_LARGE = "BaseTooLarge"
REASON_UNBOUND_SIGNATURE = "UnboundSignature"
REASON_INLINE_DIRECTORY = "InlineDirectory"
REASON_FORWARDED_NOT_TRUSTED = "ForwardedNotTrusted"
REASON_VERIFIED = "Verified"

# The tag a Web Bot Auth request signature carries, and the tag of the
# signature over a key directory response.
TAG_WEB_BOT_AUTH = "web-bot-auth"
TAG_DIRECTORY = "http-message-signatures-directory"

# Where a key directory is served from, relative to the origin a
# 'Signature-Agent' member of type 'directory' names, and its media types.
DIRECTORY_PATH = "/.well-known/http-message-signatures-directory"
DIRECTORY_MEDIA_TYPE = "application/http-message-signatures-directory+json"
JSON_MEDIA_TYPE = "application/json"
TEXT_MEDIA_TYPE = "text/plain"

# The 'Signature-Agent' member types. 'directory' is the default.
AGENT_TYPE_DIRECTORY = "directory"
AGENT_TYPE_JWKS_URI = "jwks_uri"
AGENT_TYPE_CIMD = "cimd"

# The RFC 9421 registry names of the algorithms. The Web Bot Auth protocol
# forbids shared secrets, so HMAC is never verified.
ALGORITHM_ED25519 = "ed25519"
ALGORITHM_RSA_PSS_SHA512 = "rsa-pss-sha512"
ALGORITHM_ECDSA_P256_SHA256 = "ecdsa-p256-sha256"
ALGORITHM_HMAC_SHA256 = "hmac-sha256"

# The defaults of the configuration.
DEFAULT_CACHE_SIZE = 1000
# The 'max-age' the drafts recommend a directory is served with.
DEFAULT_CACHE_LIFETIME_SECONDS = 24 * 60 * 60
# How long a failed fetch is remembered, so an outage at one agent does not
# cause a fetch per request.
DEFAULT_NEGATIVE_CACHE_LIFETIME_SECONDS = 5 * 60
# How long a request waits for a key directory before it reads Timeout.
DEFAULT_WAIT_BUDGET_SECONDS = 0.35
# The time the requests of one evaluator may spend waiting, together, as a
# number of whole wait budgets and as the share of the time passing that is
# given back. A request that comes when it is spent doesn't wait.
WAIT_ALLOWANCE_BUDGETS = 3
WAIT_ALLOWANCE_SHARE = 0.1
# The time limit on one key directory fetch, from when it starts on a thread
# to the last byte read.
DEFAULT_FETCH_TIMEOUT_SECONDS = 5.0
# The most key directory fetches run at once. A fetch spends its time waiting
# for a server to answer, so the number does not follow the processors.
DEFAULT_CONCURRENCY = 64
# The tolerance on 'created' and 'expires' for clocks that differ a little.
DEFAULT_CLOCK_SKEW_SECONDS = 60
# The longest a signature may be valid for. Zero means no limit, because the
# protocol draft only recommends one.
DEFAULT_MAX_LIFETIME_SECONDS = 0
DEFAULT_ALLOW_LEGACY_SIGNATURE_AGENT = True
# A key set carried in a 'data:' URI is chosen by whoever sent the request,
# so a signature that checks out against it says nothing about the agent.
DEFAULT_ALLOW_INLINE_DIRECTORY = False
# A web integration turns query string parameters into 'query.' evidence, so
# a visitor could otherwise have a typed signature checked in place of the
# request that arrived.
DEFAULT_TRUST_FORWARDED_EVIDENCE = False
# The most bytes read from a key directory or an agent card, whose address
# the sender of the request chooses.
DEFAULT_MAX_RESPONSE_BYTES = 256 * 1024
# How long a registry and each card it lists are kept for, from the end of
# their own fetch.
REGISTRY_LIFETIME_SECONDS = 60 * 60
# How long after its time limit the HTTP client has to end the fetch of a
# registry or an agent card. Where it is still running then, the read of that
# registry ends.
FETCH_END_SECONDS = 1
# The longest period any period setting may be given.
MAXIMUM_PERIOD_SECONDS = 365 * 24 * 60 * 60

# The most bytes a signature base may hold, counting the UTF-8 bytes of every
# line including the '@signature-params' line. A Web Bot Auth base is a few
# hundred bytes.
MAX_SIGNATURE_BASE_BYTES = 64 * 1024
# The largest RSA modulus, in bits, a signature is checked with. A larger key
# reads Invalid with the SignatureMismatch reason.
MAX_RSA_MODULUS_BITS = 8192
# The smallest RSA modulus, in bits, a signature is checked with. A smaller
# key counts as one that cannot be read, so it reads Invalid with the
# SignatureMismatch reason too.
MIN_RSA_MODULUS_BITS = 2048
# The smallest and the largest RSA public exponent a signature is checked
# with, and the most bytes it may be written in, leading zero bytes included.
# A key whose exponent is outside them, or is even, counts as one that cannot
# be read, so it reads Invalid with the SignatureMismatch reason too.
MIN_RSA_PUBLIC_EXPONENT = 3
MAX_RSA_PUBLIC_EXPONENT = 2 ** 31 - 1
MAX_RSA_PUBLIC_EXPONENT_BYTES = 4
# The most signatures tagged web-bot-auth checked for one request, because
# each can cost a directory wait and the sender writes the header.
MAXIMUM_SIGNATURES_CHECKED = 3
