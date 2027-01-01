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
Builds the signature base of RFC 9421 section 2.5, which is the text a
signature is made over.
"""

from .constants import MAX_SIGNATURE_BASE_BYTES
from .structured_field import serialize

SIGNATURE_PARAMS_NAME = "@signature-params"
SIGNATURE_PARAMS_PREFIX = '"' + SIGNATURE_PARAMS_NAME + '": '
LINE_SEPARATOR_BYTES = len(": ") + len("\n")
DEFAULT_PORTS = {"http": ":80", "https": ":443"}
# Deprecated. DEFAULT_PORTS has the port of each scheme.
DEFAULT_PORT = ":443"


def trim(value):
    """!
    A field value without the white space around it, which RFC 9110 section
    5.6.3 makes spaces and tabs and no other character.
    """
    return value.strip(" \t")


def lower_ascii(value):
    """!
    The value in lower case where all of it is ASCII, and as it is where it
    is not, so that no other character is turned into an ASCII one before
    the signature base is built.
    """
    return value.lower() if value.isascii() else value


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
    @return: The base text, which is ASCII, or None, and whether it was
    refused for holding more than MAX_SIGNATURE_BASE_BYTES bytes
    """
    length = len(SIGNATURE_PARAMS_PREFIX) + len(signature_params)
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
        # RFC 9421 section 2.5 makes the signature base ASCII, so a value
        # holding any other character cannot be written in it.
        if value is None or not value.isascii():
            return None, False
        # Nothing is joined until the whole length is known, so a base over
        # the limit costs no more than adding up the lengths. All of it is
        # ASCII, so each character is one byte.
        length += len(identifier) + len(value) + LINE_SEPARATOR_BYTES
        if length > MAX_SIGNATURE_BASE_BYTES:
            return None, True
        lines.append(identifier + ": " + value + "\n")
    # With no component, the '@signature-params' line is the whole base.
    if length > MAX_SIGNATURE_BASE_BYTES:
        return None, True
    lines.append(SIGNATURE_PARAMS_PREFIX + signature_params)
    return "".join(lines), False


def build_authority(host, scheme):
    """!
    The '@authority' value of RFC 9421 section 2.2.3, being the host in lower
    case without the default port of the scheme or an empty port. A scheme
    that is None is not known, and neither is its default port.

    @rtype: str
    @return: The authority, or None when there is no host, it is only
    white space, it has no name before the port, or its port is the default
    of one scheme and the scheme is not known
    """
    authority = lower_ascii(trim(host)) if host else None
    # RFC 9110 sections 4.2.1 and 4.2.2 make an address with an empty host
    # invalid, so a host that starts with a colon gives no authority.
    if not authority or authority.startswith(":"):
        return None
    # An IPv6 host is in square brackets and may carry a port after the
    # closing bracket, so the port separator is looked for after it.
    bracket = authority.rfind("]")
    separator = authority.find(":", bracket if bracket >= 0 else 0)
    # RFC 3986 section 6.2.3 and RFC 9110 section 4.2.3 give an address with
    # an empty port the same normal form as one with no port.
    port = authority[separator:] if separator >= 0 else ""
    if port in (":", DEFAULT_PORTS.get(scheme)):
        return authority[:separator]
    if scheme is None and port in DEFAULT_PORTS.values():
        return None
    return authority
