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
Reads and writes the RFC 8941 structured field values the three Web Bot Auth
headers carry, being a dictionary or a single item.

The parser implements the parsing algorithms of RFC 8941 section 4.2 for the
types those headers use: integers, decimals, strings, tokens, byte sequences
and booleans, with parameters and inner lists. A value it cannot read gives
None rather than raising, because every header comes from whoever sent the
request. The serializer writes the strict form of RFC 8941 section 4.1, which
RFC 9421 puts on each line of a signature base.
"""

import base64
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN

# RFC 8941 section 3.3.1 limits an integer to fifteen digits.
MAX_INTEGER_DIGITS = 15
MAX_INTEGER = 999999999999999

# RFC 8941 section 3.3.2 limits a decimal to twelve digits before the point
# and three after it.
MAX_DECIMAL_INTEGER_DIGITS = 12
MAX_DECIMAL_FRACTION_DIGITS = 3
MAX_DECIMAL_LENGTH = 16
MAX_DECIMAL_INTEGER_PART = Decimal(999999999999)
DECIMAL_STEP = Decimal("0.001")

TOKEN_PUNCTUATION = "!#$%&'*+-.^_`|~:/"
BASE64_PUNCTUATION = "+/="
BASE64_TEXT = re.compile("[A-Za-z0-9+/]*={0,2}")
KEY_PUNCTUATION = "_-.*"


class Token:

    """!
    A structured field token, kept apart from a string because the two are
    written differently.
    """

    __slots__ = ("value",)

    def __init__(self, value):
        self.value = value

    def __eq__(self, other):
        return isinstance(other, Token) and other.value == self.value

    def __hash__(self):
        return hash(("token", self.value))

    def __repr__(self):
        return "Token(" + repr(self.value) + ")"


class Item:

    """!
    A bare value with its parameters. The parameters are a list of name and
    value pairs in the order they were read. raw is the text the item was
    read from, or None for an item made in code.
    """

    __slots__ = ("value", "parameters", "raw")

    def __init__(self, value, parameters=None, raw=None):
        self.value = value
        self.parameters = parameters if parameters is not None else []
        self.raw = raw

    def get_parameter(self, name, default=None):
        return get_parameter(self.parameters, name, default)

    def has_parameter(self, name):
        return has_parameter(self.parameters, name)

    def get_string_parameter(self, name):
        return get_string_parameter(self.parameters, name)

    def get_strict_string_parameter(self, name):
        return get_strict_string_parameter(self.parameters, name)


class Member:

    """!
    The value of one dictionary member, which is either an item or an inner
    list. For an item, parameters are the item's own.
    """

    __slots__ = ("is_inner_list", "item", "items", "parameters", "raw")

    def __init__(self, item=None, items=None, parameters=None, raw=None):
        self.is_inner_list = items is not None
        self.item = item
        self.items = items
        if self.is_inner_list:
            self.parameters = parameters if parameters is not None else []
        else:
            self.parameters = item.parameters
        self.raw = raw

    def get_parameter(self, name, default=None):
        return get_parameter(self.parameters, name, default)

    def get_strict_string_parameter(self, name):
        return get_strict_string_parameter(self.parameters, name)

    def get_integer_parameter(self, name):
        """!
        The named parameter when it is an integer, else None.
        """
        value = get_parameter(self.parameters, name)
        return value if is_integer(value) else None


class Dictionary(dict):

    """!
    A structured field dictionary. A key that is repeated keeps the place it
    was first read at and takes the last value, as RFC 8941 section 4.2.2
    says, which is what assigning to a dict key already does.
    """


def is_integer(value):
    """!
    True for an integer that is not a boolean, which Python counts as one.
    """
    return isinstance(value, int) and not isinstance(value, bool)


def has_parameter(parameters, name):
    return any(key == name for key, _ in parameters)


def get_parameter(parameters, name, default=None):
    for key, value in parameters:
        if key == name:
            return value
    return default


def get_string_parameter(parameters, name):
    """!
    The named parameter when it is a string or a token, as text, else None.
    """
    value = get_parameter(parameters, name)
    if isinstance(value, str):
        return value
    if isinstance(value, Token):
        return value.value
    return None


def get_strict_string_parameter(parameters, name):
    """!
    The named parameter when it is a string, else None. RFC 9421 section
    2.3 makes each of the signature parameters keyid, alg, nonce and tag "a
    String value", and section 2.1.2 gives a component's key "as a String
    value", so one of them written as a token is not read.
    """
    value = get_parameter(parameters, name)
    return value if isinstance(value, str) else None


def parse_dictionary(text):
    """!
    Read a dictionary.

    @type text: str
    @param text: The field value
    @rtype: Dictionary
    @return: The dictionary, or None when the text is not one
    """
    if text is None:
        return None
    parser = _Parser(text)
    parser.skip_spaces()
    dictionary = Dictionary()
    while not parser.at_end():
        key = parser.key()
        if key is None:
            return None
        if parser.peek() == "=":
            parser.position += 1
            member = parser.member_value()
            if member is None:
                return None
        else:
            # A member written without a value is the boolean true with
            # whatever parameters follow it.
            start = parser.position
            parameters = parser.parameters()
            if parameters is None:
                return None
            raw = text[start:parser.position]
            member = Member(item=Item(True, parameters, raw), raw=raw)
        dictionary[key] = member
        parser.skip_optional_whitespace()
        if parser.at_end():
            break
        if parser.peek() != ",":
            return None
        parser.position += 1
        parser.skip_optional_whitespace()
        if parser.at_end():
            # RFC 8941 forbids a trailing comma.
            return None
    return dictionary


def parse_item(text):
    """!
    Read a single item.

    @type text: str
    @param text: The field value
    @rtype: Item
    @return: The item, or None when the text is not one
    """
    if text is None:
        return None
    parser = _Parser(text)
    parser.skip_spaces()
    item = parser.item()
    if item is None:
        return None
    parser.skip_spaces()
    if not parser.at_end():
        return None
    return item


class _Parser:

    def __init__(self, text):
        self.text = text
        self.position = 0

    def at_end(self):
        return self.position >= len(self.text)

    def peek(self):
        return self.text[self.position] if not self.at_end() else ""

    def skip_spaces(self):
        while self.peek() == " ":
            self.position += 1

    def skip_optional_whitespace(self):
        while self.peek() in (" ", "\t") and not self.at_end():
            self.position += 1

    def member_value(self):
        start = self.position
        if self.peek() == "(":
            items = self.inner_list()
            if items is None:
                return None
            parameters = self.parameters()
            if parameters is None:
                return None
            return Member(
                items=items,
                parameters=parameters,
                raw=self.text[start:self.position])
        item = self.item()
        if item is None:
            return None
        return Member(item=item, raw=self.text[start:self.position])

    def inner_list(self):
        self.position += 1
        items = []
        while True:
            self.skip_spaces()
            if self.at_end():
                return None
            if self.peek() == ")":
                self.position += 1
                return items
            item = self.item()
            if item is None:
                return None
            items.append(item)
            if not self.at_end() and self.peek() not in (" ", ")"):
                return None

    def item(self):
        start = self.position
        found, value = self.bare_item()
        if not found:
            return None
        parameters = self.parameters()
        if parameters is None:
            return None
        return Item(value, parameters, self.text[start:self.position])

    def parameters(self):
        parameters = []
        # Where each name is in the list, so a repeated name is found
        # without looking through the names before it.
        places = {}
        while self.peek() == ";":
            self.position += 1
            self.skip_spaces()
            name = self.key()
            if name is None:
                return None
            value = True
            if self.peek() == "=":
                self.position += 1
                found, value = self.bare_item()
                if not found:
                    return None
            # RFC 8941 section 4.2.3.2 overwrites a repeated parameter in
            # its original position, so the last one written wins.
            place = places.get(name)
            if place is None:
                places[name] = len(parameters)
                parameters.append((name, value))
            else:
                parameters[place] = (name, value)
        return parameters

    def key(self):
        first = self.peek()
        if not (_is_lower_alpha(first) or first == "*"):
            return None
        start = self.position
        self.position += 1
        while not self.at_end():
            current = self.peek()
            if _is_lower_alpha(current) or _is_digit(current) or \
                    current in KEY_PUNCTUATION:
                self.position += 1
            else:
                break
        return self.text[start:self.position]

    def bare_item(self):
        current = self.peek()
        if current == "":
            return False, None
        if current == '"':
            return self.string()
        if current == ":":
            return self.byte_sequence()
        if current == "?":
            return self.boolean()
        if current == "-" or _is_digit(current):
            return self.number()
        if _is_alpha(current) or current == "*":
            return self.token()
        return False, None

    def string(self):
        self.position += 1
        characters = []
        while not self.at_end():
            current = self.peek()
            self.position += 1
            if current == "\\":
                escaped = self.peek()
                if escaped not in ('"', "\\") or escaped == "":
                    return False, None
                self.position += 1
                characters.append(escaped)
            elif current == '"':
                return True, "".join(characters)
            elif current < " " or current >= "\x7f":
                return False, None
            else:
                characters.append(current)
        return False, None

    def byte_sequence(self):
        self.position += 1
        start = self.position
        while not self.at_end() and self.peek() != ":":
            # Only the base64 alphabet may sit between the two colons.
            if not _is_base64_character(self.peek()):
                return False, None
            self.position += 1
        if self.at_end():
            return False, None
        encoded = self.text[start:self.position]
        self.position += 1
        # RFC 8941 section 4.2.7 says a parser should not fail when the
        # padding is absent, so it is put back here. A length one over a
        # multiple of four cannot be base64 at all.
        remainder = len(encoded) % 4
        if remainder == 1:
            return False, None
        encoded += "=" * ((4 - remainder) % 4)
        decoded = decode_base64(encoded)
        return decoded is not None, decoded

    def boolean(self):
        self.position += 1
        current = self.peek()
        if current == "0":
            self.position += 1
            return True, False
        if current == "1":
            self.position += 1
            return True, True
        return False, None

    def number(self):
        start = self.position
        if self.peek() == "-":
            self.position += 1
        if not _is_digit(self.peek()):
            return False, None
        integer_digits = 0
        fraction_digits = 0
        is_decimal = False
        length = 0
        while not self.at_end():
            current = self.peek()
            if _is_digit(current):
                if is_decimal:
                    fraction_digits += 1
                else:
                    integer_digits += 1
            elif current == "." and not is_decimal:
                if integer_digits > MAX_DECIMAL_INTEGER_DIGITS:
                    return False, None
                is_decimal = True
            else:
                break
            length += 1
            self.position += 1
            if length > (MAX_DECIMAL_LENGTH if is_decimal
                         else MAX_INTEGER_DIGITS):
                return False, None
        text = self.text[start:self.position]
        if is_decimal:
            if fraction_digits < 1 or \
                    fraction_digits > MAX_DECIMAL_FRACTION_DIGITS:
                return False, None
            try:
                return True, Decimal(text)
            except InvalidOperation:
                return False, None
        return True, int(text)

    def token(self):
        start = self.position
        self.position += 1
        while not self.at_end() and _is_token_character(self.peek()):
            self.position += 1
        return True, Token(self.text[start:self.position])


def _is_lower_alpha(character):
    return "a" <= character <= "z" and character != ""


def _is_alpha(character):
    return character != "" and (
        "a" <= character <= "z" or "A" <= character <= "Z")


def _is_digit(character):
    return character != "" and "0" <= character <= "9"


def _is_token_character(character):
    return _is_alpha(character) or _is_digit(character) or \
        (character != "" and character in TOKEN_PUNCTUATION)


def decode_base64(text):
    """!
    Decode base64 text that has its padding. The length and the padding are
    checked here, because which of them b64decode refuses depends on the
    version of Python.

    @rtype: bytes
    @return: The bytes, or None when the text is not base64
    """
    if len(text) % 4 != 0 or BASE64_TEXT.fullmatch(text) is None:
        return None
    return base64.b64decode(text, validate=True)


def _is_base64_character(character):
    return _is_alpha(character) or _is_digit(character) or \
        character in BASE64_PUNCTUATION


def serialize(value):
    """!
    Write the strict form of a dictionary, a member or an item.

    @type value: Dictionary | Member | Item
    @param value: What to write
    @rtype: str
    @return: The strict serialization
    @raise ValueError: when a value cannot be carried, such as an integer
    over fifteen digits or a string with a character outside printable ASCII
    """
    parts = []
    if isinstance(value, Dictionary):
        _append_dictionary(parts, value)
    elif isinstance(value, Member):
        _append_member(parts, value)
    elif isinstance(value, Item):
        _append_item(parts, value)
    else:
        raise ValueError("Only a dictionary, a member or an item is written.")
    return "".join(parts)


def _append_dictionary(parts, dictionary):
    first = True
    for key, member in dictionary.items():
        if not first:
            parts.append(", ")
        first = False
        parts.append(key)
        if not member.is_inner_list and member.item.value is True:
            # RFC 8941 section 4.1.2 writes a member whose value is true as
            # the bare key.
            _append_parameters(parts, member.parameters)
        else:
            parts.append("=")
            _append_member(parts, member)


def _append_member(parts, member):
    if member.is_inner_list:
        parts.append("(")
        for index, item in enumerate(member.items):
            if index > 0:
                parts.append(" ")
            _append_item(parts, item)
        parts.append(")")
        _append_parameters(parts, member.parameters)
    else:
        _append_item(parts, member.item)


def _append_item(parts, item):
    _append_bare_value(parts, item.value)
    _append_parameters(parts, item.parameters)


def _append_parameters(parts, parameters):
    for name, value in parameters:
        parts.append(";")
        parts.append(name)
        if value is True:
            continue
        parts.append("=")
        _append_bare_value(parts, value)


def _append_bare_value(parts, value):
    if isinstance(value, bool):
        parts.append("?1" if value else "?0")
    elif isinstance(value, str):
        _append_string(parts, value)
    elif isinstance(value, Token):
        # The parser only builds a token from characters the token grammar
        # allows, so they go out as they came in.
        parts.append(value.value)
    elif isinstance(value, int):
        if value < -MAX_INTEGER or value > MAX_INTEGER:
            raise ValueError(
                "A structured field integer holds at most fifteen digits.")
        parts.append(str(value))
    elif isinstance(value, Decimal):
        _append_decimal(parts, value)
    elif isinstance(value, (bytes, bytearray)):
        parts.append(":")
        parts.append(base64.b64encode(bytes(value)).decode("ascii"))
        parts.append(":")
    else:
        raise ValueError(
            "A structured field cannot carry a value of type '" +
            type(value).__name__ + "'.")


def _append_decimal(parts, value):
    rounded = value.quantize(DECIMAL_STEP, rounding=ROUND_HALF_EVEN)
    # The digit check comes after the rounding, because rounding can carry
    # into a thirteenth digit.
    if abs(rounded.to_integral_value(rounding="ROUND_DOWN")) > \
            MAX_DECIMAL_INTEGER_PART:
        raise ValueError(
            "A structured field decimal holds at most twelve digits before "
            "the decimal point.")
    if rounded == 0:
        rounded = abs(rounded)
    text = format(rounded, "f")
    whole, _, fraction = text.partition(".")
    fraction = fraction.rstrip("0") or "0"
    parts.append(whole + "." + fraction)


def _append_string(parts, value):
    parts.append('"')
    for character in value:
        if character < " " or character >= "\x7f":
            raise ValueError(
                "A structured field string carries printable ASCII only.")
        if character in ('"', "\\"):
            parts.append("\\")
        parts.append(character)
    parts.append('"')
