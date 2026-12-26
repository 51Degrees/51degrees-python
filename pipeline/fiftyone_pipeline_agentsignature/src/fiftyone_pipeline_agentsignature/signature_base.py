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
Builds the signature base of RFC 9421 section 2.5, which is the text a
signature is made over.
"""

from .constants import MAX_SIGNATURE_BASE_BYTES
from .structured_field import serialize

SIGNATURE_PARAMS_NAME = "@signature-params"
SIGNATURE_PARAMS_PREFIX = '"' + SIGNATURE_PARAMS_NAME + '": '
LINE_SEPARATOR_BYTES = len(": ") + len("\n")
DEFAULT_PORTS = {"http": ":80"}
DEFAULT_PORT = ":443"


def has_repeated_identifier(components):
    """!
    Whether a list of covered components names one component more than
    once. RFC 9421 section 2.1 has each identifier occur only once.
    Comparing strict serializations catches two spellings of one identifier.
    """
    seen = set()
    for component in components:
        identifier = serialize(component)
        if identifier in seen:
            return True
        seen.add(identifier)
    return False


def build_signature_base(components, signature_params, resolve):
    """!
    Build the signature base.

    @type components: list
    @param components: The covered components, as structured field items
    @type signature_params: str
    @param signature_params: The text of the '@signature-params' line
    @type resolve: callable
    @param resolve: Given a component's name and its item, gives the
    component's value, or None when it cannot be found
    @rtype: tuple
    @return: The base text, or None, and whether it was refused for holding
    more than MAX_SIGNATURE_BASE_BYTES bytes
    """
    length = _utf8_length(SIGNATURE_PARAMS_PREFIX + signature_params)
    lines = []
    seen = set()
    for component in components:
        name = component.value
        # RFC 9421 section 2.1 requires every identifier to be a string.
        if not isinstance(name, str):
            return None, False
        # Each line starts with the strict serialization of its identifier,
        # as RFC 9421 section 2.5 writes it.
        identifier = serialize(component)
        if identifier in seen:
            return None, False
        seen.add(identifier)
        value = resolve(name, component)
        if value is None:
            return None, False
        # Nothing is joined until the whole length is known, so a base over
        # the limit costs no more than adding up the lengths.
        length += _utf8_length(identifier) + _utf8_length(value) + \
            LINE_SEPARATOR_BYTES
        if length > MAX_SIGNATURE_BASE_BYTES:
            return None, True
        lines.append(identifier + ": " + value + "\n")
    lines.append(SIGNATURE_PARAMS_PREFIX + signature_params)
    return "".join(lines), False


def _utf8_length(text):
    # Half of a surrogate pair, which evidence decoded from bytes that are
    # not UTF-8 can hold, counts the three bytes it is written in.
    return len(text.encode("utf-8", errors="surrogatepass"))


def build_authority(host, scheme):
    """!
    The '@authority' value of RFC 9421 section 2.2.3, being the host in lower
    case without the default port of the scheme.

    @rtype: str
    @return: The authority, or None when there is no host
    """
    if not host:
        return None
    authority = host.strip().lower()
    default_port = DEFAULT_PORTS.get(scheme, DEFAULT_PORT)
    # An IPv6 host is in square brackets and may carry a port after the
    # closing bracket, so the port separator is looked for after it.
    bracket = authority.rfind("]")
    separator = authority.find(":", bracket if bracket >= 0 else 0)
    if separator >= 0 and authority[separator:] == default_port:
        authority = authority[:separator]
    return authority
