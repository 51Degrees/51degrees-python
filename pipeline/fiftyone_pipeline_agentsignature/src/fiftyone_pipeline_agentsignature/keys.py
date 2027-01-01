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
The keys an agent publishes, read from a key directory or an agent card,
which are JSON Web Key sets (RFC 7517).
"""

import base64
import hashlib
import json
import math
import unicodedata

from .structured_field import decode_base64

# A key time above this is taken to be in milliseconds, which some agents
# write where the standard uses seconds. It is about the year 5138 in
# seconds and March 1973 in milliseconds.
MILLISECOND_THRESHOLD = 100000000000
MILLISECONDS_PER_SECOND = 1000

# The range of seconds since the epoch that a point in time can hold, being
# the first and last seconds of the years 1 and 9999.
MIN_UNIX_SECONDS = -62135596800
MAX_UNIX_SECONDS = 253402300799

# A JSON number written with more digits than a 64 bit whole number holds is
# read as a fraction, so a long one costs no more than a short one.
MAX_WHOLE_NUMBER_DIGITS = 19

# How many levels of objects and arrays a document may have, the outermost
# one included.
MAX_JSON_DEPTH = 64

# The longest text from a key directory or an agent card that becomes a
# property value, in characters.
MAX_PROPERTY_TEXT_CHARACTERS = 256


def base64url_decode(text):
    """!
    Decode base64url text with or without its padding.

    @rtype: bytes
    @return: The bytes, or None when the text is not base64url
    """
    if not isinstance(text, str):
        return None
    padded = text.replace("-", "+").replace("_", "/")
    remainder = len(padded) % 4
    if remainder == 1:
        return None
    padded += "=" * ((4 - remainder) % 4)
    return decode_base64(padded)


def base64url_encode(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _refuse_constant(name):
    raise ValueError("JSON does not carry " + name)


def _parse_whole_number(text):
    digits = len(text) - (1 if text.startswith("-") else 0)
    return int(text) if digits <= MAX_WHOLE_NUMBER_DIGITS else float(text)


def parse_json(text):
    """!
    Read JSON text, giving None when it is not JSON. NaN and Infinity are
    refused, as JSON does not have them, and so is text holding half of a
    UTF-16 surrogate pair, which is not Unicode text, and a document nested
    more than MAX_JSON_DEPTH levels deep.
    """
    if not text:
        return None
    try:
        root = json.loads(text, parse_constant=_refuse_constant,
                          parse_int=_parse_whole_number)
    except (ValueError, RecursionError):
        return None
    return root if _can_be_used(root) else None


def _can_be_used(root):
    # Walked without recursion, as the document may nest deeply. Each value is
    # kept with the number of objects and arrays that hold it.
    pending = [(root, 0)]
    while pending:
        value, depth = pending.pop()
        if isinstance(value, (dict, list)) and depth >= MAX_JSON_DEPTH:
            return False
        if isinstance(value, str):
            if not _is_unicode(value):
                return False
        elif isinstance(value, dict):
            for key, item in value.items():
                if not _is_unicode(key):
                    return False
                pending.append((item, depth + 1))
        elif isinstance(value, list):
            pending.extend((item, depth + 1) for item in value)
    return True


def _is_unicode(text):
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def get_string(source, name):
    value = source.get(name) if isinstance(source, dict) else None
    return value if isinstance(value, str) else None


def get_property_text(source, name):
    """!
    Text that becomes a property value, or None when it is absent, longer
    than MAX_PROPERTY_TEXT_CHARACTERS or holds a control character, because
    whoever publishes the directory or card writes it.
    """
    value = get_string(source, name)
    if value is None or len(value) > MAX_PROPERTY_TEXT_CHARACTERS or \
            any(unicodedata.category(c) == "Cc" for c in value):
        return None
    return value


def get_integer(source, name):
    """!
    A whole number from a JSON number, a fraction cut to its whole part, or
    text holding a whole number. None for anything else, a number that is
    not finite included.
    """
    value = source.get(name) if isinstance(source, dict) else None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if math.isfinite(value) else None
    if isinstance(value, str):
        text = value.strip()
        if len(text.lstrip("+-")) > MAX_WHOLE_NUMBER_DIGITS:
            return None
        try:
            return int(text, 10)
        except ValueError:
            return None
    return None


class JsonWebKey:

    """!
    One key of a directory. Times are seconds since the epoch, or None.
    """

    def __init__(self, source):
        self.key_type = get_string(source, "kty")
        self.key_id = get_string(source, "kid")
        self.use = get_string(source, "use")
        self.algorithm = get_string(source, "alg")
        self.curve = get_string(source, "crv")
        self.x = get_string(source, "x")
        self.y = get_string(source, "y")
        self.modulus = get_string(source, "n")
        self.exponent = get_string(source, "e")
        self.not_before = self._read_time(get_integer(source, "nbf"))
        self.expires = self._read_time(get_integer(source, "exp"))
        # Whether either time was written in milliseconds.
        self.times_were_in_milliseconds = any(
            value is not None and value > MILLISECOND_THRESHOLD
            for value in (get_integer(source, "nbf"),
                          get_integer(source, "exp")))
        self._thumbprint = None

    @staticmethod
    def parse(source):
        """!
        Read a key from a JSON object.

        @rtype: JsonWebKey
        @return: The key, or None when the object names no key type
        """
        if not isinstance(source, dict) or not get_string(source, "kty"):
            return None
        return JsonWebKey(source)

    @property
    def thumbprint(self):
        """!
        The RFC 7638 thumbprint, or an empty string when the key cannot be
        fingerprinted.
        """
        if self._thumbprint is None:
            self._thumbprint = compute_thumbprint(self) or ""
        return self._thumbprint

    def is_valid_at(self, seconds):
        """!
        Whether the key was valid at the time, given in seconds since the
        epoch.
        """
        if self.not_before is not None and seconds < self.not_before:
            return False
        if self.expires is not None and seconds > self.expires:
            return False
        return True

    def _read_time(self, value):
        if value is None:
            return None
        if value > MILLISECOND_THRESHOLD:
            value //= MILLISECONDS_PER_SECOND
        if value < MIN_UNIX_SECONDS or value > MAX_UNIX_SECONDS:
            return None
        return value


class KeyDirectory:

    """!
    A key directory, which is a JSON Web Key set with the purpose and the
    signature agent the directory may state.
    """

    def __init__(self, keys, purpose, signature_agent=None):
        self.keys = keys
        self.purpose = purpose
        self.signature_agent = signature_agent

    @property
    def times_were_in_milliseconds(self):
        """!
        Whether any key has a time in milliseconds, where the drafts use
        seconds.
        """
        return any(key.times_were_in_milliseconds for key in self.keys)

    @staticmethod
    def parse(source):
        """!
        Read a directory from JSON text or from a JSON object already read.

        @rtype: KeyDirectory
        @return: The directory, or None when it holds no key
        """
        root = parse_json(source) if isinstance(source, str) else source
        if not isinstance(root, dict):
            return None
        listed = root.get("keys")
        if not isinstance(listed, list):
            return None
        keys = [key for key in map(JsonWebKey.parse, listed)
                if key is not None]
        if not keys:
            return None
        return KeyDirectory(
            keys, get_property_text(root, "purpose"),
            get_property_text(root, "signature_agent"))

    def find_key(self, key_id):
        """!
        The key whose thumbprint is the key id, or failing that the key whose
        kid is, or None.
        """
        if not key_id:
            return None
        for key in self.keys:
            if key.thumbprint == key_id:
                return key
        for key in self.keys:
            if key.key_id == key_id:
                return key
        return None


class AgentCard:

    """!
    A signature agent card, which is the Client ID Metadata Document an agent
    publishes about itself, with the keys it signs with.
    """

    def __init__(self, root, client_id, jwks_uri, jwks):
        self.client_id = client_id
        self.client_name = get_property_text(root, "client_name")
        self.jwks_uri = jwks_uri
        self.jwks = jwks
        web_bot_auth = root.get("web_bot_auth")
        if not isinstance(web_bot_auth, dict):
            web_bot_auth = {}
        self.product_token = get_property_text(
            web_bot_auth, "rfc9309-product-token")
        self.purpose = get_property_text(web_bot_auth, "purpose")

    @staticmethod
    def parse(text, card_url):
        """!
        Read a card fetched from card_url. The card's client_id must be the
        address it was fetched from, and it may carry its keys inline or name
        an address for them, but not both.

        @rtype: AgentCard
        @return: The card, or None when it cannot be read
        """
        root = parse_json(text)
        if not isinstance(root, dict):
            return None
        client_id = get_string(root, "client_id")
        if not client_id or client_id != card_url:
            return None
        jwks_uri = get_string(root, "jwks_uri")
        jwks_object = root.get("jwks")
        if not isinstance(jwks_object, dict):
            jwks_object = None
        if jwks_uri and jwks_object is not None:
            return None
        jwks = None
        if jwks_object is not None:
            jwks = KeyDirectory.parse(jwks_object)
            if jwks is None:
                return None
        return AgentCard(root, client_id, jwks_uri, jwks)


def canonical_json(key):
    """!
    The JSON RFC 7638 section 3 hashes for a key's thumbprint, holding the
    required members of the key type in order, or None when the key type is
    not fingerprinted or a required member is missing.
    """
    if key is None:
        return None
    if key.key_type == "OKP":
        # RFC 8037 Appendix A.3.
        members = (("crv", key.curve), ("kty", key.key_type), ("x", key.x))
    elif key.key_type == "EC":
        members = (("crv", key.curve), ("kty", key.key_type), ("x", key.x),
                   ("y", key.y))
    elif key.key_type == "RSA":
        members = (("e", key.exponent), ("kty", key.key_type),
                   ("n", key.modulus))
    else:
        return None
    # A member that is not Unicode text has no UTF-8 form to hash.
    if any(not value or not _is_unicode(value) for _, value in members):
        return None
    return "{" + ",".join(
        '"' + name + '":"' + _escape(value) + '"'
        for name, value in members) + "}"


def _escape(value):
    escaped = []
    for character in value:
        if character == '"':
            escaped.append('\\"')
        elif character == "\\":
            escaped.append("\\\\")
        elif character < " ":
            escaped.append("\\u%04x" % ord(character))
        else:
            escaped.append(character)
    return "".join(escaped)


def compute_thumbprint(key):
    """!
    The RFC 7638 thumbprint of a key, being the base64url SHA-256 hash of its
    canonical JSON, or None when the key cannot be fingerprinted.
    """
    canonical = canonical_json(key)
    if canonical is None:
        return None
    return base64url_encode(
        hashlib.sha256(canonical.encode("utf-8")).digest())
