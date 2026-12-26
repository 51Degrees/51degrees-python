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
Pairs the members of the Signature-Input and Signature headers into the
signatures a request carries.
"""

from .constants import TAG_WEB_BOT_AUTH
from .structured_field import serialize


class SignatureCandidate:

    """!
    One signature a request carries, being a Signature-Input member that is
    an inner list and the Signature member of the same label that is a byte
    sequence.
    """

    def __init__(self, label, member, signature):
        self.label = label
        self.covered_components = member.items
        # RFC 9421 section 2.5 puts the strict serialization of the member
        # on the '@signature-params' line.
        self.signature_params = serialize(member)
        self.signature = signature
        self.created = member.get_integer_parameter("created")
        self.expires = member.get_integer_parameter("expires")
        # RFC 9421 section 2.3 makes each of these a String, so one written
        # as a token reads as absent. A keyid that is a token is then
        # missing, and a tag that is a token is not web-bot-auth.
        self.key_id = member.get_strict_string_parameter("keyid")
        self.tag = member.get_strict_string_parameter("tag")
        self.nonce = member.get_strict_string_parameter("nonce")
        self.algorithm = member.get_strict_string_parameter("alg")


def _is_byte_sequence(member):
    return not member.is_inner_list and \
        isinstance(member.item.value, bytes)


def build_candidates(signature_input, signature):
    """!
    Pair every Signature-Input member with its signature.

    @type signature_input: Dictionary
    @param signature_input: The parsed Signature-Input header
    @type signature: Dictionary
    @param signature: The parsed Signature header
    @rtype: list
    @return: A SignatureCandidate for each member, in the order of
    Signature-Input, or None when the two headers do not pair up member for
    member
    """
    if signature_input is None or signature is None or \
            len(signature_input) == 0 or \
            len(signature_input) != len(signature):
        return None
    candidates = []
    for label, member in signature_input.items():
        if not member.is_inner_list:
            return None
        value = signature.get(label)
        if value is None or not _is_byte_sequence(value):
            return None
        candidates.append(
            SignatureCandidate(label, member, value.item.value))
    return candidates


def carries_web_bot_auth(signature_input, signature):
    """!
    Whether the two headers carry a signature tagged web-bot-auth, which is a
    Signature-Input member whose value is an inner list with the parameter
    tag="web-bot-auth", and a Signature member of the same label whose value
    is a byte sequence. RFC 9421 sections 4.1 and 4.2 define those value
    types, and section 5.2 of the Web Bot Auth protocol draft says the tag
    must be web-bot-auth. Section 2.3 makes the tag a String, so a tag
    written as a token is not web-bot-auth. Other members do not matter.

    @type signature_input: Dictionary
    @param signature_input: The parsed Signature-Input header
    @type signature: Dictionary
    @param signature: The parsed Signature header
    @rtype: bool
    """
    for label, member in signature_input.items():
        if member.is_inner_list and \
                member.get_strict_string_parameter("tag") == \
                TAG_WEB_BOT_AUTH:
            value = signature.get(label)
            if value is not None and _is_byte_sequence(value):
                return True
    return False
