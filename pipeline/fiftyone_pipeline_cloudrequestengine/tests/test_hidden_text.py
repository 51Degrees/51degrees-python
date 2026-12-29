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

"""What is hidden in a text, whichever way the text writes it, and in an
exception and what it holds."""

import json
import pathlib
import random
import re
import sys
import unittest
import urllib.error
import urllib.parse

from fiftyone_pipeline_cloudrequestengine import _hidden_text
from fiftyone_pipeline_cloudrequestengine._hidden_text import HIDDEN, HiddenValues

KEY = "SECRET+KEY/123"


# Values, each with a name and a text that is close to it.
NEAR = (
    ("one other letter in the middle", "a" * 100 + "b" + "a" * 100,
     "a" * 800),
    ("one other letter second", "ab" + "a" * 200, "a" * 800),
    ("one other letter last", "a" * 200 + "b", "a" * 800),
    ("one that repeats, but not a whole number of times",
     "ab" * 100 + "a", "ab" * 100),
    ("the same, with a text that nearly goes on", "ab" * 100 + "a",
     ("ab" * 99 + "ac") * 4))


class HttpError(Exception):
    """An error as an HTTP library gives one."""


class Held:
    """An object of the caller's that fails where it is read."""

    def __getattribute__(self, name):
        raise AssertionError("%s was read" % name)

    __str__ = __repr__ = __iter__ = __len__ = __eq__ = __bool__ = \
        lambda self, *_: object.__getattribute__(self, "refused")

    __hash__ = object.__hash__


def http_error(value):
    """An error with a status, a code, a cause, a response, and the request
    twice. The key is in the texts and the containers it holds."""
    error = HttpError("Status 503 for " + KEY + " and " + value)
    error.status = 503
    error.code = "E_TIMED_OUT 5"
    error.url = "https://example.com/5?license=" + KEY
    error.headers = {"Retry-After": "5", "X-Echo": KEY}
    error.sent = [("license", KEY), ("sealed", value)]
    error.request = Held()
    error.response = Held()
    error.held = {"request": error.request, "key": KEY}
    error.__cause__ = OSError(104, "sent " + KEY)
    error.__cause__.detail = "reset 104"
    return error


class HiddenTextTests(unittest.TestCase):

    def assert_no_part(self, key, text):
        # A part is any four characters of the key together.
        for start in range(len(key) - 3):
            self.assertNotIn(key[start:start + 4].lower(), text.lower())

    def test_every_form_of_a_value_is_hidden(self):
        for form in (
                KEY, KEY.lower(), urllib.parse.quote(KEY, safe=""),
                "SECRET%2bKEY%2f123", "SECRET+KEY%2F123",
                "SECRET\\u002BKEY\\/123", "SECRET\\u002bKEY\\u002f123",
                "\\u0053ECRET+KEY/12\\u0033", "SECRET%2BK\\u0045Y%2f123",
                "SECRET\\u00252BKEY\\/123",
                "\\\\u0053ECRET\\\\u002BKEY\\\\/123"):
            with self.subTest(form=form):
                text = 'É \\"100%25\\" a{0}z %2B\\n'
                self.assertEqual(text.format(HIDDEN),
                                 HiddenValues([KEY]).hide(text.format(form)))

    def test_a_space_and_symbols_are_found(self):
        value = 'a b+c/"d\\é😀'
        for form in (value, urllib.parse.quote_plus(value),
                     urllib.parse.quote(value, safe=""),
                     'a b+c\\/\\"d\\\\\\u00e9\\ud83d\\ude00'):
            with self.subTest(form=form):
                self.assertEqual("<" + HIDDEN + ">", HiddenValues(
                    [], [value]).hide("<" + form + ">"))
                # The key overlaps the end of the value in the first text, and
                # is beside it in the second.
                hidden = HiddenValues(["\U0001f600KEY"], [value])
                # The last character of the value is written as one or twelve.
                kept = form[:-1 if form == value else -12]
                self.assertEqual("<" + kept + HIDDEN + ">",
                                 hidden.hide("<" + form + "KEY>"))
                self.assertEqual(
                    "<" + HIDDEN + HIDDEN + ">",
                    HiddenValues(["KEY"], [value]).hide("<" + form + "KEY>"))

    def test_a_value_is_hidden_with_and_without_the_space_around_it(self):
        given = " \tsealed result\n"
        for hidden in (HiddenValues([given]), HiddenValues([KEY], [given])):
            for form in (given, "sealed result", "sealed+result",
                         urllib.parse.quote(given),
                         urllib.parse.quote_plus(given),
                         json.dumps(given)[1:-1]):
                with self.subTest(form=form):
                    self.assertEqual("a=" + HIDDEN + "&b",
                                     hidden.hide("a=" + form + "&b"))
            self.assertEqual(
                '["' + HIDDEN + '"]', hidden.hide_in_json('["sealed result"]'))

    def test_other_text_is_kept(self):
        for text in ("", "SECRET", "SECRET KEY/123", "%", "%2", "%zz", "\\",
                     "\\u00", "\\ud83d", "\\q", "\ud800"):
            with self.subTest(text=text):
                self.assertIs(text, HiddenValues([KEY]).hide(text))
        self.assertEqual("a b", HiddenValues(["", " ", None]).hide("a b"))

    def test_the_text_is_the_same_for_every_value_that_overlaps_the_key(self):
        key = "aaTESTKEY+NOTREAL/123aa"
        before = "aaa The license key aa"
        after = "aa was refused aaa"
        for written in (key, key.lower(), urllib.parse.quote(key, safe=""),
                        "\\u0061aTESTKEY\\u002bNOTREAL\\/123a\\u0061"):
            text = before + written + after
            shown = HiddenValues([key]).hide(text)
            self.assert_no_part(key, shown)
            self.assertEqual(before + HIDDEN + after, shown)
            for n in range(1, len(key) + 1):
                start, end = key[:n], key[-n:]
                for value in (
                        before[4:] + start, before[4:] + start[:-1] + "x",
                        end + after[:14], "x" + end[1:] + after[:14],
                        "key aa" + urllib.parse.quote(start, safe=""),
                        start[-1] + "x"):
                    given = HiddenValues([key], [value]).hide(text)
                    self.assert_no_part(key, given)
                    self.assertEqual(shown, given, value)

    def test_a_value_that_overlaps_itself_is_hidden_whole(self):
        for value, text in (
                ("abcabc", "abcabcabc"), ("aabaa", "aabaabaa"),
                ("aabaa", "aabaaabaa"), ("aba", "abababa"),
                ("ababa", "abababababa"), ("abaab", "abaababaabaab")):
            with self.subTest(value=value):
                self.assertEqual("x" + HIDDEN + "y", HiddenValues(
                    [], [value]).hide("x" + text + "y"))
        self.assertEqual("x" + HIDDEN + "y", HiddenValues(
            [], ["ABCD", "EFGH"]).hide("xABCDEFGHy"))

    def test_every_match_is_found(self):
        chance = random.Random(1)

        def text(most):
            return "".join(chance.choice("ab")
                           for _ in range(chance.randint(1, most)))

        for _ in range(5000):
            value, within = text(6), text(24)
            hidden = [any(within.startswith(value, start) for start in range(
                max(0, at - len(value) + 1), at + 1))
                for at in range(len(within))]
            self.assertEqual(
                re.sub("#+", HIDDEN, "".join(
                    "#" if gone else kept
                    for gone, kept in zip(hidden, within))),
                HiddenValues([], [value]).hide(within), (value, within))

    def test_every_match_clear_of_a_key_is_found(self):
        chance = random.Random(2)

        def text(least, most):
            return "".join(chance.choice("ab")
                           for _ in range(chance.randint(least, most)))

        for _ in range(5000):
            key, value, within = text(2, 5), text(1, 4), text(4, 24)
            marks = ["."] * len(within)
            for start in range(len(within)):
                if within.startswith(key, start):
                    marks[start:start + len(key)] = "K" * len(key)
            keys = list(marks)
            for start in range(len(within)):
                if within.startswith(value, start) \
                        and "K" not in keys[start:start + len(value)]:
                    marks[start:start + len(value)] = "V" * len(value)
            self.assertEqual(
                re.sub("K+|V+", HIDDEN, "".join(
                    kept if mark == "." else mark
                    for mark, kept in zip(marks, within))),
                HiddenValues([key], [value]).hide(within),
                (key, value, within))

    def test_a_value_clear_of_the_key_is_hidden(self):
        for key in ("aTESTKEY", "bTESTKEY"):
            given = HiddenValues([key], ["aa"]).hide("aaa" + key + " aa")
            self.assert_no_part(key, given)
            self.assertEqual(HIDDEN + HIDDEN + " " + HIDDEN, given)
        for key in ("TESTKEYa", "TESTKEYb"):
            given = HiddenValues([key], ["aa"]).hide(key + "aaa")
            self.assert_no_part(key, given)
            self.assertEqual(HIDDEN + HIDDEN, given)

    def test_a_json_document_keeps_every_other_character(self):
        document = ('{ "n": 9007199254740993, "KEY": [51.50, "\\"KEY\\n",'
                    ' "\\u003cp>"], "n": -0.0 }')
        self.assertEqual(
            document.replace("KEY", HIDDEN),
            HiddenValues([KEY]).hide_in_json(
                document.replace("KEY", "SECRET\\u002bKEY/12\\u0033")))
        self.assertEqual('{"a": "' + HIDDEN, HiddenValues([KEY]).hide_in_json(
            '{"a": "' + KEY))
        self.assertEqual(
            '[1123456789, "(hidden)", -123456789, "(hidden)"]',
            HiddenValues(["123456789"]).hide_in_json(
                '[1123456789, 123456789, -123456789, "123456789"]'))

    def test_a_value_beside_a_text_close_to_it_is_hidden(self):
        for name, value, almost in NEAR:
            for how, written in (
                    ("as written", almost),
                    ("escaped", "".join("\\u%04x" % ord(letter)
                                        for letter in almost))):
                text = KEY.lower() + " " + value + " " + written
                with self.subTest(name, how=how):
                    # The text close to the value is kept.
                    self.assertEqual(
                        HIDDEN + " " + HIDDEN + " " + written,
                        HiddenValues([KEY], [value]).hide(text))

    def test_a_run_of_matches_beside_the_key_is_hidden(self):
        run = "a" * 500
        text = run + KEY + run
        for key in (KEY, "a" + KEY + "a"):
            for value in ("a", "aa", "aaa"):
                with self.subTest(key=key, value=value):
                    self.assertEqual(
                        HIDDEN * 3, HiddenValues([key], [value]).hide(text))

    def test_a_value_given_more_than_once_is_hidden(self):
        run = "a" * 50
        # A value with a space is looked for as a form writes it too.
        for values in (["a", "A"], ["a", "b c"]):
            with self.subTest(values=values):
                self.assertEqual(
                    HIDDEN + "\\%+" + HIDDEN,
                    HiddenValues([], values * 3).hide(run + "\\%+" + run))

    def test_a_text_with_matches_or_escapes_all_through_it(self):
        letters = "abcdefghij"
        apart = "".join(letter + "." for letter in letters)
        for name, text, values, shown in (
                ("one that touches", "a" * 1000, ["a"], HIDDEN),
                ("letters all through", letters * 100,
                 [letters[at:2 * at + 1] for at in range(8)] + ["z z"],
                 HIDDEN),
                ("each apart", apart * 50, list(letters) + ["z z"],
                 (HIDDEN + ".") * 500),
                ("one that overlaps and touches", "ababa" + "aba" * 330,
                 ["aba"], HIDDEN),
                ("escapes all through", "%78" * 300, ["a", "z z"],
                 "%78" * 300)):
            for keys in ([KEY], [KEY] + values):
                with self.subTest(name, keys=len(keys)):
                    given = HiddenValues(keys, values).hide(
                        text + " \\n %41 +")
                    self.assertEqual(shown + " ", given[:len(shown) + 1])

    def test_a_value_is_hidden_on_each_side_of_a_key_or_a_placeholder(self):
        run = "(" * 50
        values = ["(" * length for length in range(1, 9)]
        for text, keys, shown in (
                # The placeholder in the text stays, beside what is hidden.
                (run + "hidden)", [], HIDDEN * 2),
                (run + "KEY(" + run, ["KEY("], HIDDEN * 3),
                (run + "KEY" + run + "KEY" + run, ["KEY"], HIDDEN * 5)):
            with self.subTest(keys=keys, text=text):
                self.assertEqual(shown, HiddenValues(keys, values).hide(text))

    def test_a_value_is_hidden_in_a_body_of_other_strings(self):
        value = "b" * 100
        entries = ["entry %d" % index for index in range(20)]
        body = json.dumps(entries + [KEY, value])
        shown = json.dumps(entries + [HIDDEN, HIDDEN])
        hidden = HiddenValues([KEY], [value])
        for hide in (hidden.hide, hidden.hide_in_json):
            with self.subTest(hide.__name__):
                self.assertEqual(shown, hide(body))

    def test_what_replaced_the_key_is_not_searched(self):
        for value in ("hidden", "hid", "(", "n)", HIDDEN):
            with self.subTest(value=value):
                hidden = HiddenValues([KEY], [value])
                self.assertEqual("Refused " + HIDDEN + ".",
                                 hidden.hide("Refused " + KEY + "."))
                self.assertEqual(
                    '["Refused ' + HIDDEN + '."]',
                    hidden.hide_in_json('["Refused ' + KEY + '."]'))
                # Nor is it in a text that is gone through again.
                self.assertEqual("Refused " + HIDDEN + ".",
                                 hidden.hide("Refused " + HIDDEN + "."))

    def test_a_text_that_is_not_json_is_searched_as_text(self):
        for key in ('KEY"QUOTED', '"KEY', 'KEY"'):
            for text, shown in (
                    ('{"errors": ["Refused ' + key + '"]}',
                     '{"errors": ["Refused ' + HIDDEN + '"]}'),
                    ('["' + key + '", "' + key + '",',
                     '["' + HIDDEN + '", "' + HIDDEN + '",')):
                with self.subTest(key=key, text=text):
                    self.assertEqual(
                        shown, HiddenValues([key]).hide_in_json(text))

    def test_a_string_with_half_a_surrogate_pair_can_be_encoded(self):
        given = HiddenValues([KEY]).hide_in_json(
            '["\u00e9\\ud83d ' + KEY + '"]')
        given.encode("utf-8")
        self.assertEqual(["\u00e9\ud83d " + HIDDEN], json.loads(given))

    def test_an_exception_has_the_values_left_out_of_its_message_alone(self):
        for value, shown in (
                ("sealed=result", "Status 503 for {0} and {0}"),
                ("STATUS", "{0} 503 for {0} and {0}"),
                ("5", "Status {0}03 for {0} and {0}"),
                ("secret", "Status 503 for {0} and {0}"),
                ("hidden", "Status 503 for {0} and {0}")):
            with self.subTest(value=value):
                error = http_error(value)
                before = dict(vars(error))
                cause, message = error.__cause__, str(error.__cause__)
                hidden = HiddenValues([KEY], [value])
                hidden.hide_in_error(error)
                hidden.hide_in_error(error)
                self.assertEqual(
                    shown.format(HIDDEN), str(error))
                self.assertEqual(list(before), list(vars(error)))
                for name, held in before.items():
                    self.assertIs(held, getattr(error, name), name)
                self.assertIs(cause, error.__cause__)
                self.assertEqual(message, str(cause))

    def test_an_exception_that_writes_its_message_from_an_attribute(self):
        class Written(Exception):
            def __init__(self, message):
                super().__init__()
                self.message = message
                self.other = message

            def __str__(self):
                return "Failed: " + self.message

        error = Written("sent " + KEY)
        HiddenValues([KEY]).hide_in_error(error)
        self.assertEqual("Failed: sent " + HIDDEN, str(error))
        self.assertEqual("sent " + KEY, error.other)
        # An attribute the message isn't written from is kept.
        class Apart(Written):
            """Holds a reason that is no part of its message."""

            def __str__(self):
                return "5 Failed"

        error = Apart("sent")
        error.reason = "route 5"
        HiddenValues([KEY], ["5"]).hide_in_error(error)
        self.assertEqual("route 5", error.reason)
        for error in (OSError(5, "sent " + KEY),
                      OSError(5, "sent", "sent " + KEY),
                      OSError(5, "sent", "a", None, "sent " + KEY),
                      urllib.error.URLError("sent " + KEY),
                      urllib.error.HTTPError(
                          "https://a.example/", 403, "sent " + KEY, {},
                          None)):
            with self.subTest(kind=type(error)):
                HiddenValues([KEY]).hide_in_error(error)
                self.assert_no_part(KEY, str(error))
                self.assertIn("sent " + HIDDEN, str(error))

    def test_an_exception_whose_message_is_that_of_another(self):
        # The shape an HTTP library gives for a connection that fails.
        inner = OSError(5, "no route to /?license=" + KEY)
        inner.other = KEY
        middle = ValueError("retries", inner)
        error = HttpError(middle, 5, None)
        error.request = request = object()
        HiddenValues([KEY]).hide_in_error(error)
        self.assert_no_part(KEY, str(error))
        self.assertIn("license=" + HIDDEN, str(error))
        self.assertIs(middle, error.args[0])
        self.assertIs(inner, middle.args[1])
        self.assertIs(request, error.request)
        self.assertEqual(KEY, inner.other)
        # One that has no part in the message is left as it is.
        apart = ValueError("sent " + KEY)
        error = OSError(5, "no route", None, None, None)
        error.__cause__ = apart
        HiddenValues([KEY]).hide_in_error(error)
        self.assertEqual("sent " + KEY, str(apart))
        # Two that hold each other.
        first, second = ValueError(KEY), ValueError(KEY)
        first.args, second.args = (second,), (first,)
        HiddenValues([KEY]).hide_in_error(first)

    def test_the_notes_and_the_members_of_a_group_are_covered(self):
        class Group(Exception):
            """Holds others, as an exception group does."""

        text = "sent " + KEY + " sealed"
        shown = "sent " + HIDDEN + " " + HIDDEN
        member, inner = ValueError(text), Group("one failed")
        inner.exceptions = (member,)
        error = Group("two failed")
        error.exceptions = members = (OSError(5, text), inner)
        error.__notes__ = notes = [text, 5]
        member.__notes__ = [text]
        error.__cause__ = ValueError(text)
        # A group that holds itself.
        inner.exceptions += (error,)
        HiddenValues([KEY], ["sealed"]).hide_in_error(error)
        self.assertEqual("two failed", str(error))
        self.assertIs(members, error.exceptions)
        self.assertEqual((5, shown), members[0].args)
        self.assertEqual(shown, str(member))
        self.assertIs(notes, error.__notes__)
        self.assertEqual([shown, 5], notes)
        self.assertEqual([shown], member.__notes__)
        self.assertEqual(text, str(error.__cause__))

    @unittest.skipIf(sys.version_info < (3, 11), "no ExceptionGroup")
    def test_the_built_in_exception_group_is_covered(self):
        text = "sent " + KEY + " sealed"
        shown = "sent " + HIDDEN + " " + HIDDEN
        member, deep = ValueError(text), OSError(5, text)
        inner = ExceptionGroup("one failed", [deep])
        error = ExceptionGroup(text, [member, inner])
        error.add_note(text)
        HiddenValues([KEY], ["sealed"]).hide_in_error(error)
        self.assertEqual((member, inner), error.exceptions)
        self.assertEqual(shown, str(member))
        self.assertEqual((5, shown), deep.args)
        self.assertEqual([shown], error.__notes__)
        # The message of the group itself is as it came.
        self.assertEqual(text, error.message)

    def test_an_exception_that_cannot_be_changed_stays_as_it_is(self):
        class Fixed(Exception):
            def __setattr__(self, name, value):
                raise AttributeError(name)

        class Silent(Exception):
            def __str__(self):
                raise ValueError("no message")

        for kind in (Fixed, Silent):
            with self.subTest(kind=kind):
                HiddenValues([KEY]).hide_in_error(kind("sent " + KEY))
        error = Fixed("sent " + KEY)
        HiddenValues([KEY]).hide_in_error(error)
        self.assertEqual(("sent " + KEY,), error.args)

    def test_an_exception_without_the_key_is_not_changed(self):
        error = HttpError("no route", 5, None)
        error.request = object()
        before, args = dict(vars(error)), error.args
        HiddenValues([KEY], ["yes", "sealed"]).hide_in_error(error)
        self.assertEqual(before, vars(error))
        self.assertIs(args, error.args)

    def test_each_package_holds_the_same_module(self):
        name = "fiftyone_pipeline_did"
        other = (pathlib.Path(__file__).resolve().parents[2]
                 / name / "src" / name / "_hidden_text.py")
        if not other.exists():
            self.skipTest("the other package is not beside this one")
        self.assertEqual(
            other.read_text("utf-8"),
            pathlib.Path(_hidden_text.__file__).read_text("utf-8"))


if __name__ == "__main__":
    unittest.main()
