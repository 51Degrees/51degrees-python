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

"""Leaves a License Key, a sealed result, and a transaction out of the text a
package gives out, however the text writes them. The 51Did package and the
Cloud Request Engine each hold a copy of this module, as neither needs the
other. See
https://github.com/51Degrees/specifications/blob/main/pipeline-specification/features/human-confidence.md
"""

import json
import re
from array import array

#: What a hidden value reads as.
HIDDEN = "(hidden)"

# What joins several License Keys in one setting.
_KEY_SEPARATOR = re.compile("[,|]")
# The escapes of a JSON string, in lower case, where a pair of surrogates
# stands for one character, and the two more that Python's own errors use.
_JSON_ESCAPE = re.compile(
    rb"\\(?:u(d[89ab][0-9a-f]{2})\\u(d[c-f][0-9a-f]{2})|u([0-9a-f]{4})"
    rb"|x([0-9a-f]{2})|([\"'\\/bfnrt]))")
_JSON_LETTERS = {b"b": b"\b", b"f": b"\f", b"n": b"\n", b"r": b"\r",
                 b"t": b"\t"}
_PERCENT_ESCAPE = re.compile(rb"%([0-9a-f]{2})")
# A form writes a space as a plus sign.
_FORM_ESCAPE = re.compile(rb"%([0-9a-f]{2})|\+")
_SURROGATE = re.compile("[\ud800-\udfff]")
# A string or a number of a JSON document.
_JSON_TOKEN = re.compile(r'"[^"\\]*(?:\\.[^"\\]*)*"|-?[0-9][0-9.eE+-]*',
                         re.DOTALL)
# What is between the name of a member and its value.
_JSON_COLON = re.compile(r"\s*:\s*")
# What _find marks a License Key, and any other value, with. A License Key and
# another value beside it are two places.
_KEY = 1
_OTHER = 2
_MARKED = re.compile(rb"\x01+|\x02+")
_AS_OTHER = bytes.maketrans(b"\x01", b"\x02")
# The attributes an exception can write its message from, besides its args.
_MESSAGE_ATTRIBUTES = ("strerror", "reason", "msg", "message", "filename",
                       "filename2")


def license_keys(setting):
    """What to hide for a License Key setting, being the setting whole and,
    where it joins several keys with ``,`` or ``|``, each of them."""
    if not setting:
        return ()
    return (setting,) + tuple(
        key.strip() for key in _KEY_SEPARATOR.split(setting) if key.strip())


class HiddenValues:
    """The values to hide. Each is found in any letter case of A to Z, as
    written, percent-encoded as in a URL or a form, and escaped as in a JSON
    string, whichever of its characters are encoded."""

    def __init__(self, keys, others=()):
        """``keys`` are the License Keys, and ``others`` the other values,
        such as a sealed result. Blank values are left out."""
        self._keys = _lowered(keys)
        self._others = _lowered(others) - self._keys
        self._spaced = any(b" " in value
                           for value in self._keys | self._others)

    def hide(self, text):
        """The text with each value left out whole. Every value is looked for
        in the text as it came, the License Keys first. A text with none of
        them is returned as it is.

        Another value that overlaps a License Key is left as it is outside the
        key. A placeholder already in the text is left as it is too."""
        found = self._find(_lower(text))
        if found is None:
            return text
        written = _encoded(text)
        placeholder = HIDDEN.encode()
        kept = bytearray()
        end = 0
        for place in _MARKED.finditer(found):
            kept += written[end:place.start()]
            kept += placeholder
            end = place.end()
        kept += written[end:]
        return kept.decode("utf-8", "surrogatepass")

    def hide_in_json(self, text):
        """The JSON document with each value left out of every string in it,
        the names of members included. A number that is a value, such as a
        License Key of digits only, becomes a string. The other strings and
        numbers, and all that is between them, keep every character. A text
        that is not JSON is searched as text."""
        if self._find(_lower(text)) is None:
            return text
        try:
            json.loads(text)
        except (ValueError, RecursionError):
            return self.hide(text)

        def token(match):
            written = match.group()
            if written[0] != '"':
                return json.dumps(HIDDEN) \
                    if _lower(written) in self._keys | self._others \
                    else written
            value = json.loads(written)
            hidden = self.hide(value)
            # A surrogate on its own can only be written as an escape.
            return written if hidden == value else json.dumps(
                hidden, ensure_ascii=written.isascii()
                or _SURROGATE.search(hidden) is not None)

        return _JSON_TOKEN.sub(token, text)

    def hide_in_null_reasons(self, text, ending="nullreason"):
        """The JSON document with each value left out of its null reasons, being
        each string whose member name ends with ``ending``, in any letter case.
        A reason with nothing left out keeps every character, and so does all
        that is outside the reasons. A text that is not JSON is returned as it
        is."""
        if self._find(_lower(text)) is None:
            return text
        try:
            json.loads(text)
        except (ValueError, RecursionError):
            return text
        # Where the value of the last member with such a name begins.
        begins = None

        def token(match):
            nonlocal begins
            written = match.group()
            is_reason = match.start() == begins
            begins = None
            if written[0] != '"':
                return written
            value = json.loads(written)
            if is_reason:
                hidden = self.hide(value)
                return written if hidden == value else json.dumps(hidden)
            colon = _JSON_COLON.match(text, match.end())
            if colon is not None and value.lower().endswith(ending):
                begins = colon.end()
            return written

        return _JSON_TOKEN.sub(token, text)

    def hide_in_error(self, error):
        """Leaves each value out of the message of an exception that the
        caller's own transport raised, and changes nothing else. The message
        is the strings in its ``args``, the message of an exception in them,
        and for a class that writes it from an attribute, that attribute. Its
        notes and the members of an exception group are treated the same. What
        can't be changed stays as it is."""
        def shown(value):
            # What replaced a value before is not searched, as one exception
            # can come from many calls.
            return HIDDEN.join(map(self.hide, value.split(HIDDEN))) \
                if isinstance(value, str) else value

        def held(each):
            message = str(each)
            return shown(message) != message

        def change(each, name):
            value = getattr(each, name, None)
            safe = tuple(map(shown, value)) if name == "args" \
                else shown(value)
            if safe != value:
                message = str(each)
                setattr(each, name, safe)
                if name != "args" and str(each) == message:
                    # The message isn't written from this attribute.
                    setattr(each, name, value)

        left, seen = [error], set()
        while left:
            each = left.pop()
            if id(each) in seen:
                continue
            seen.add(id(each))
            for name in ("args",) + _MESSAGE_ATTRIBUTES:
                try:
                    if name != "args" and not held(each):
                        break
                    change(each, name)
                except Exception:
                    # The caller's exception is worth more than one about it.
                    pass
            try:
                notes = getattr(each, "__notes__", None)
                if isinstance(notes, list):
                    notes[:] = map(shown, notes)
            except Exception:
                pass
            for name in ("exceptions", "args"):
                try:
                    if name == "exceptions" or held(each):
                        left += [one for one in getattr(each, name, None) or ()
                                 if isinstance(one, BaseException)]
                except Exception:
                    pass

    def _find(self, text):
        """The text's matches, for a text given in lower case, whichever of its
        characters are escaped, or None where it has none. Each byte of the
        text has a mark, _KEY in a License Key, _OTHER in another value, and 0
        elsewhere."""
        if not self._keys and not self._others:
            return None
        readings = [_Reading(text)]

        def read(reading, escape, character):
            # A reading with no escape in it is the one searched already.
            decoded = reading.decoded(escape, character)
            if decoded is not reading:
                readings.append(decoded)

        # The second time is for JSON quoted in a JSON string.
        for _ in range(2):
            if b"\\" in readings[-1].text:
                read(readings[-1], _JSON_ESCAPE, _of_json)
        for reading in list(readings):
            if b"%" in reading.text:
                read(reading, _PERCENT_ESCAPE, _of_percent)
            if self._spaced and b"+" in reading.text:
                read(reading, _FORM_ESCAPE, _of_percent)
        keys = _marked(readings, self._keys)
        others = None
        if self._others:
            blocked = _marked(readings[:1], (HIDDEN.encode(),))
            others = _marked(readings, self._others, _either(keys, blocked))
        if others is not None:
            others = others.translate(_AS_OTHER)
        return _either(keys, others)


class _Reading:
    """A text in lower case, as written or with its escapes decoded."""

    def __init__(self, text, source=None, escapes=()):
        self.text = text
        #: The reading this one was decoded from, or None for the text as
        #: written, and where each escape begins and ends in this one and
        #: ends in that one, one after the other.
        self._source = source
        self._escapes = escapes

    def decoded(self, escape, character):
        """This reading with its escapes decoded, or this one itself where it
        has none."""
        kept = bytearray()
        escapes = array("Q")
        end = 0
        for match in escape.finditer(self.text):
            kept += self.text[end:match.start()]
            begins = len(kept)
            kept += character(match).lower()
            end = match.end()
            escapes.extend((begins, len(kept), end))
        if not escapes:
            return self
        kept += self.text[end:]
        return _Reading(bytes(kept), self, escapes)

    def _pieces(self):
        """For each escape, where the text before it, the escape, and what is
        after it begin in the source, and how long it is in this reading."""
        before = end = 0
        escapes = iter(self._escapes)
        for begins, ends, after in zip(escapes, escapes, escapes):
            yield before, before + begins - end, after, ends - begins
            before, end = after, ends

    def marks_from(self, marks):
        """The marks of the text as written, as those of this reading. An
        escape with a mark in any part of it is marked."""
        if self._source is None:
            return marks
        marks = self._source.marks_from(marks)
        given = bytearray()
        after = 0
        for before, start, after, length in self._pieces():
            given += marks[before:start]
            given += (b"\0" if marks.find(1, start, after) == -1
                      else b"\1") * length
        return given + marks[after:]

    def marks_to(self, marks):
        """The marks of this reading, as those of the text as written. An
        escape is marked whole."""
        if self._source is None:
            return marks
        given = bytearray()
        at = 0
        for before, start, after, length in self._pieces():
            begins = at + start - before
            given += marks[at:begins]
            given += marks[begins:begins + 1] * (after - start)
            at = begins + length
        return self._source.marks_to(given + marks[at:])


def _of_json(match):
    high, low, code, byte, letter = match.groups()
    code = code or byte
    if letter is not None:
        return _JSON_LETTERS.get(letter, letter)
    if code is not None:
        return _encoded(chr(int(code, 16)))
    return _encoded(chr(
        0x10000 + ((int(high, 16) - 0xD800) << 10) + int(low, 16) - 0xDC00))


def _of_percent(match):
    code = match.group(1)
    return b" " if code is None else bytes((int(code, 16),))


def _marked(readings, values, blocked=None):
    """A mark for each byte of the text as written that is in a match of one
    of the values in one of its readings, or None where nothing matches. A
    match that overlaps a mark of ``blocked`` is left out."""
    found = None
    for reading in readings:
        marks = bytearray(len(reading.text))
        clear_of = None if blocked is None else reading.marks_from(blocked)
        for value in values:
            _mark(marks, reading.text, value, clear_of)
        if 1 in marks:
            found = _either(found, reading.marks_to(marks))
    return found


def _mark(marks, text, value, blocked):
    """Marks the matches of a value in a text, each only from where the one
    before it ends."""
    length = len(value)
    block = -1 if blocked is None else blocked.find(1)
    done = 0
    for start, end, repeat in _matches(text, value):
        if -1 < block < start:
            block = blocked.find(1, start)
        if not start <= block < end:
            if length == 1 and end - start == 1:
                marks[start] = 1
            else:
                done = max(start, done)
                marks[done:end] = b"\1" * (end - done)
            done = end
            continue
        match = start
        while match <= end - length:
            if -1 < block < match:
                block = blocked.find(1, match)
            # The matches that end by the next blocked place are marked as
            # one, and the first that begins after that place comes next.
            clear = block if match <= block < end else end
            if clear - match >= length:
                stop = clear - (clear - match - length) % repeat
                done = max(match, done)
                marks[done:stop] = b"\1" * (stop - done)
                done = stop
            after = blocked.find(0, block) if clear < end else -1
            if after == -1:
                break
            match = after + (match - after) % repeat


def _either(first, second):
    """The marks that are in either, each of which can be None."""
    if first is None or second is None:
        return second if first is None else first
    return (int.from_bytes(first, "big") | int.from_bytes(second, "big")
            ).to_bytes(len(first), "big")


def _matches(text, value):
    """The start and the end of each run of matches of the value in the text,
    and how far apart the matches in it start. Python's own search finds the
    first match of a run, and the run goes on for as long as the text repeats
    the end of the value."""
    overlap = 1 if len(value) == 1 else None
    start = text.find(value)
    while start != -1:
        end = start + len(value)
        if overlap is None and text.find(
                value, start + 1, end + len(value) - 1) != -1:
            overlap = _repeat(value)
        repeat = overlap or len(value)
        last = value[-repeat:]
        while text.startswith(last, end):
            end += repeat
        yield start, end, repeat
        start = text.find(value, end - len(value) + 1)


def _repeat(value):
    """The shortest distance at which the value matches itself, being its
    length less the longest start that is also its end. Each start is found
    from the shorter ones."""
    shorter = [0] * len(value)
    matched = 0
    for index in range(1, len(value)):
        while matched and value[index] != value[matched]:
            matched = shorter[matched - 1]
        if value[index] == value[matched]:
            matched += 1
        shorter[index] = matched
    return len(value) - matched


def _encoded(text):
    return text.encode("utf-8", "surrogatepass")


def _lowered(values):
    """The values that aren't blank, each as given and without the white space
    around it."""
    return {_lower(form) for value in values if value and value.strip()
            for form in (value, value.strip())}


def _lower(text):
    """The text as bytes with A to Z in lower case, so every character keeps
    its place."""
    return _encoded(text).lower()
