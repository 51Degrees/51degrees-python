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
The cloud getting started example with a cloud service that fails: one that
can't be reached, one that refuses the resource key, and one that fails once
the pipeline is built. Each time the example logs what went wrong in one
line, with the resource key hidden, and ends normally. The cloud service is
a stand-in or a port nothing listens on, so these tests need no key and no
network.
"""

import unittest
import warnings
from unittest import mock

from fiftyone_ipintelligence_examples.cloud import gettingstarted_console

from . import test_cloud_paid_key_note as cloud
from .test_cloud_web_unreachable import RESOURCE_KEY, refusing_endpoint


class KeptLogger:
    """A logger that keeps what it is given."""

    def __init__(self):
        self.entries = []

    def log(self, level, message):
        self.entries.append((level, message))


def run_against(endpoint):
    """Runs the example, and returns what it printed and the errors it
    logged."""
    printed, logger = [], KeptLogger()
    # The engine warns when it can't ask what the key carries as it is built.
    with warnings.catch_warnings(), \
            mock.patch.dict("os.environ", {"NO_PROXY": "*"}):
        warnings.simplefilter("ignore")
        gettingstarted_console.GettingStartedConsole().run(
            RESOURCE_KEY, logger, printed.append, endpoint)
    return printed, [message for level, message in logger.entries
                     if level == "error"]


def endpoint_of(server):
    return f"http://127.0.0.1:{server.server_address[1]}/api/v4/"


class CloudGettingStartedFailureTests(unittest.TestCase):

    def assert_says_why(self, printed, errors, reason):
        said = [message for message in errors if reason in message]
        self.assertEqual(1, len(said), errors)
        self.assertNotIn(RESOURCE_KEY, said[0])
        self.assertNotIn("Results:", "".join(printed))

    def test_a_service_that_cannot_be_reached(self):
        printed, errors = run_against(refusing_endpoint())
        self.assert_says_why(
            printed, errors, "The cloud service could not be reached.")

    def test_a_service_that_refuses_the_resource_key(self):
        def refuse(handler):
            handler.answer(400, {"errors": [
                f"'{RESOURCE_KEY}' is not a valid Resource Key."]})

        with cloud.stand_in_cloud(cloud.FREE) as server, \
                mock.patch.object(cloud.StandInHandler, "reply", refuse):
            printed, errors = run_against(endpoint_of(server))
        self.assert_says_why(
            printed, errors,
            "The cloud service gave an answer that could not be used.")

    def test_a_service_that_fails_when_an_address_is_looked_up(self):
        reply = cloud.StandInHandler.reply

        def fail_lookups(handler):
            if ".json" in handler.path:
                handler.answer(500, {"errors": ["The service is failing."]})
            else:
                reply(handler)

        with cloud.stand_in_cloud(cloud.FREE) as server, \
                mock.patch.object(
                    cloud.StandInHandler, "reply", fail_lookups):
            printed, errors = run_against(endpoint_of(server))
        self.assert_says_why(
            printed, errors,
            "The cloud service gave an answer that could not be used.")


if __name__ == "__main__":
    unittest.main()
