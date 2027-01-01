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

import unittest

from fiftyone_pipeline_core.constants import Constants
from fiftyone_pipeline_core.passed_on import is_passed_on, passed_on_value

PAGE = "https://example.com/a"


class PassedOnTests(unittest.TestCase):

    def test_which_keys_are_passed_on(self):
        for key in list(Constants.EVIDENCE_NEVER_PASSED_ON) + [
                "header.authorization", "header.proxy-authorization",
                "server.header.authorization",
                "x.header.proxy-authorization"]:
            for spelling in (key, key.upper(), key.title()):
                self.assertFalse(is_passed_on(spelling), spelling)
        for key in ("header.host", "server.request-method", "query.my-host",
                    "x.query.host", "authorization", "query.authorization",
                    "header.x-authorization", "header.authorization-x",
                    "myheader.authorization", "header.referer", "nodot", ""):
            self.assertTrue(is_passed_on(key), key)

    def test_the_value_that_is_passed_on(self):
        for key, value, expected in (
                ("header.referer", PAGE + "?q=1", PAGE),
                ("HEADER.Referer", PAGE + "?q=1?r=2", PAGE),
                ("server.header.referer", PAGE + "?", PAGE),
                ("header.referer", PAGE + "#b?q=1", PAGE + "#b"),
                ("header.referer", b"/a?q=1", b"/a"),
                ("header.referer", ["/a?q=1", "/b?q=2"], "['/a"),
                ("header.referer", "?q=1", ""),
                ("header.referer", "", ""),
                ("header.referer", PAGE, PAGE),
                ("header.referer", 5, 5),
                ("header.referer", None, None),
                ("header.x-referer", PAGE + "?q=1", PAGE + "?q=1"),
                ("myheader.referer", PAGE + "?q=1", PAGE + "?q=1"),
                ("query.referer", PAGE + "?q=1", PAGE + "?q=1"),
                ("header.user-agent", "a?b", "a?b")):
            with self.subTest(key=key, value=value):
                self.assertEqual(expected, passed_on_value(key, value))


if __name__ == "__main__":
    unittest.main()
