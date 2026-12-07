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
ReplacedString writes text that needs no change as it is, without mapping
each character. These tests check it gives the same text and flags as
mapping each character does, for many strings of every kind of character.
"""

import random
import unittest

from fiftyone_pipeline_engines_fiftyone.share_usage import (
    SHARE_USAGE_MAX_EVIDENCE_LENGTH, XML_ENTITIES, ReplacedString,
    is_valid_xml_char)

# Characters of each kind: plain, written as entities, not allowed in XML,
# at the edges of the allowed ranges, and outside the Basic Multilingual
# Plane.
CHARACTERS = [
    "abcXYZ 0123/.;()",
    "&<>\"'",
    "\x00\x01\x08\x0b\x0c\x0e\x1f\t\n\r",
    "퟿�￾￿\U00010000\U0010ffff",
    "é中\U0001F600",
]

# The strings checked, enough to mix every kind many times over.
STRINGS = 20000


def mapped(text):
    """The text and whether it was escaped, mapping each character."""
    escaped = False
    result = []
    for char in text[0:SHARE_USAGE_MAX_EVIDENCE_LENGTH]:
        if not is_valid_xml_char(ord(char)):
            escaped = True
            result.append("\\x%04x" % ord(char))
        else:
            result.append(XML_ENTITIES.get(char, char))
    return "".join(result), escaped


class ReplacedStringTests(unittest.TestCase):

    def test_same_as_mapping_each_character(self):
        choose = random.Random(1)
        for _ in range(STRINGS):
            text = "".join(
                choose.choice(choose.choice(CHARACTERS))
                for _ in range(choose.randint(0, 40)))
            replaced = ReplacedString(text)
            self.assertEqual(
                mapped(text), (replaced.result, replaced.escaped), repr(text))

    def test_long_text_is_cut_and_flagged(self):
        text = "a" * (SHARE_USAGE_MAX_EVIDENCE_LENGTH + 5)
        replaced = ReplacedString(text)
        self.assertEqual(
            "a" * SHARE_USAGE_MAX_EVIDENCE_LENGTH, replaced.result)
        self.assertTrue(replaced.truncated)
        self.assertFalse(replaced.escaped)


if __name__ == "__main__":
    unittest.main()
