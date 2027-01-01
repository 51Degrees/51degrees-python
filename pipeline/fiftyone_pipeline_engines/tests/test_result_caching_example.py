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
The result caching example is run here as a person runs it, from the command
line, with none of the _51DEGREES_ environment variables set. It needs no
key, no data file and no network. It counts the numbers its engine checks
rather than timing them, so what it prints is the same on any machine.
"""

import os
import re
import subprocess
import sys
import unittest

# The product folder. Each link's utm_content is the path of the example
# below this folder.
PRODUCT = os.path.abspath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", ".."))

EXAMPLE = os.path.join(
    PRODUCT, "fiftyone_pipeline_engines", "examples", "result_caching.py")

README = os.path.join(PRODUCT, "readme.md")

# How long to wait for the example before failing, so a run that never
# ends cannot hold up the tests.
RUN_TIMEOUT_SECONDS = 120

# The start of the name of every 51Degrees environment variable.
SETTING_PREFIX = "_51DEGREES_"

# What the example prints before the Find out more section. Without a cache
# the engine checks the repeated number again. With one it doesn't.
RESULTS = [
    "Without a cache:",
    "2147483647 is prime. Numbers checked so far: 1",
    "2147483647 is prime. Numbers checked so far: 2",
    "2147483649 is not prime. Numbers checked so far: 3",
    "",
    "With a cache:",
    "2147483647 is prime. Numbers checked so far: 1",
    "2147483647 is prime. Numbers checked so far: 1",
    "2147483649 is not prime. Numbers checked so far: 2",
]

# The heading of the Find out more section, and the line above it.
HEADING = "Find out more:"
RULE = "=" * 79

# A line of the section, which is a tab, a label and a link.
SECTION_LINE = re.compile(r"\t(?P<label>[^:\t]+): (?P<url>https://\S+)")

# A 51degrees.com link, which carries exactly these five parameters in
# this order.
TAGGED_LINK = re.compile(
    r"https://51degrees\.com/[^\s?]*"
    r"\?utm_source=code&utm_medium=example&utm_campaign=51degrees-python"
    r"&utm_content=fiftyone_pipeline_engines-examples-result_caching\.py"
    r"&utm_term=find-out-more-[a-z0-9._-]+")


class ResultCachingExampleTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        environment = {
            name: value for name, value in os.environ.items()
            if not name.upper().startswith(SETTING_PREFIX)}
        cls.completed = subprocess.run(
            [sys.executable, EXAMPLE], capture_output=True, text=True,
            env=environment, timeout=RUN_TIMEOUT_SECONDS)
        cls.lines = cls.completed.stdout.splitlines()

    def test_the_example_exits_cleanly(self):
        self.assertEqual(0, self.completed.returncode, self.completed.stderr)

    def test_the_cache_answers_a_number_checked_before(self):
        self.assertEqual(RESULTS, self.lines[:len(RESULTS)])

    def test_the_header_shows_what_the_example_prints(self):
        with open(EXAMPLE, encoding="utf-8") as file:
            source = file.read()
        shown = "\n".join(("# " + line).rstrip() for line in RESULTS)
        self.assertIn(shown, source)

    def test_the_example_ends_with_the_find_out_more_section(self):
        heading = self.lines.index(HEADING)
        self.assertEqual(len(RESULTS) + 1, heading)
        self.assertEqual(RULE, self.lines[heading - 1])
        section = self.lines[heading + 1:]
        self.assertTrue(section, "The section lists no links")
        for line in section:
            match = SECTION_LINE.fullmatch(line)
            self.assertIsNotNone(match, line)
            if "51degrees.com/" in match.group("url"):
                self.assertIsNotNone(
                    TAGGED_LINK.fullmatch(match.group("url")), line)

    def test_the_readme_lists_the_example(self):
        with open(README, encoding="utf-8") as file:
            self.assertIn(
                "fiftyone_pipeline_engines/examples/result_caching.py",
                file.read())


if __name__ == "__main__":
    unittest.main()
