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

"""The error handling section of the usage sharing specification."""

import unittest

from fiftyone_pipeline_core.basiclist_evidence_keyfilter import \
    BasicListEvidenceKeyFilter
from fiftyone_pipeline_core.flowelement import FlowElement
from fiftyone_pipeline_core.logger import Logger
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_engines_fiftyone import share_usage
from fiftyone_pipeline_engines_fiftyone.share_usage import ShareUsage

from .test_share_usage_accepts_no_evidence import NO_DEFAULT_ELEMENTS


class UnreadableFilterElement(FlowElement):
    """An element whose filter raises while fails is set."""

    def __init__(self):
        super(UnreadableFilterElement, self).__init__()
        self.datakey = "unreadable"
        self.fails = True
        self.asked = 0

    def get_evidence_key_filter(self):
        self.asked += 1
        if self.fails:
            raise ConnectionError("no list of keys")
        return BasicListEvidenceKeyFilter(["query.campaign"])

    def process_internal(self, flowdata):
        self.asked = 0


class RecordingLogger(Logger):

    def __init__(self):
        super(RecordingLogger, self).__init__("debug")
        self.logged = []

    def log_internal(self, level, log):
        if "Usage sharing" in log["message"]:
            self.logged.append((level, log["message"]))


class ShareUsageFailureTests(unittest.TestCase):

    def setUp(self):
        self.element = UnreadableFilterElement()
        self.usage = ShareUsage(
            requested_package_size=1000, endpoint="http://127.0.0.1:9")
        self.logger = RecordingLogger()
        self.pipeline = PipelineBuilder(
            dict(NO_DEFAULT_ELEMENTS, suppress_process_exceptions=True)) \
            .add_logger(self.logger) \
            .add(self.element).add(self.usage).build()

    def process(self, agent="a"):
        data = self.pipeline.create_flowdata()
        data.evidence.add("header.user-agent", agent)
        data.evidence.add("query.campaign", "1")
        data.evidence.add("query.other", "2")
        data.process()
        return data

    def test_an_error_is_logged(self):
        data = self.process()

        self.assertNotIn("shareusage", data.errors)
        self.assertEqual(1, len(self.logger.logged))
        level, message = self.logger.logged[0]
        self.assertEqual("warning", level)
        self.assertIn("no list of keys", message)
        self.assertEqual([], self.usage.share_data)

    def test_the_filter_is_read_once(self):
        self.process()

        self.assertEqual(1, self.element.asked)

    def test_how_often_an_error_is_logged(self):
        every = share_usage.FAILURE_LOG_EVERY_REQUESTS
        for number in range(every):
            self.process(str(number))
        self.assertEqual(2, len(self.logger.logged))

        # A request that is shared starts the count again.
        self.element.fails = False
        self.process("shared")
        self.element.fails = True
        self.process("after")
        self.assertEqual(3, len(self.logger.logged))


if __name__ == "__main__":
    unittest.main()
