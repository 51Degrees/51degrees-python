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
The live 51Did tests take the cloud to have held the 51Did back when it
handed out the browser tests. This runs that decision with no network and
made-up browser test names.
"""

from .test_did_client_live import waits_for_browser_tests


def test_the_browser_tests_are_found_by_javascript_properties():
    """The helper finds the browser tests that javascriptProperties lists.
    Where the answer has no list, any non-empty browserderived Property is
    taken as one."""
    requested = {"humanconfidence": None}
    for answer, handed in (
            ({"derived": requested,
              "browserderived": {"q7hx2b": "run()"}}, True),
            ({"derived": requested,
              "browserderived": {"Q7Hx2b": "run()", "k2mz9p": ""},
              "javascriptProperties": ["BrowserDerived.q7hx2b"]}, True),
            ({"derived": requested,
              "browserderived": {"w4tlabel": "x"},
              "javascriptProperties": ["browserderived.q7hx2b"]}, False),
            ({"derived": requested,
              "browserderived": {"q7hx2b": "run()"},
              "javascriptProperties": ["browserderived.r5vn3d"]}, False),
            ({"derived": requested,
              "browserderived": {"r5vn3d": "run()", "q7hx2b": ""},
              "javascriptProperties": ["browserderived.R5Vn3D"]}, True),
            ({"derived": requested,
              "browserderived": {"q7hx2b": " ",
                                 "q7hx2bnullreason": "Not covered."}},
             False),
            ({"browserderived": {"q7hx2b": "run()"}}, False)):
        assert waits_for_browser_tests(answer) is handed, answer
