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

"""The package beside a fiftyone_pipeline_core that does not have the rules
for the evidence that is passed on."""

import importlib
import sys
import unittest
from unittest.mock import patch

from fiftyone_pipeline_core import passed_on
from fiftyone_pipeline_core.constants import Constants
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_engines.basic_dictionary_cache import \
    BasicDictionaryCache

from .test_evidence_left_out import StandIn

PACKAGE = "fiftyone_pipeline_cloudrequestengine"


class OlderCoreTests(unittest.TestCase):

    def setUp(self):
        """Import the package again beside a core without the names."""

        self.never = Constants.EVIDENCE_NEVER_PASSED_ON
        modules = patch.dict(sys.modules)
        modules.start()
        self.addCleanup(modules.stop)
        for name in list(sys.modules):
            if name.partition(".")[0] == PACKAGE:
                del sys.modules[name]
        # None in sys.modules makes the import fail, as a missing one does.
        sys.modules["fiftyone_pipeline_core.passed_on"] = None
        del Constants.EVIDENCE_NEVER_PASSED_ON
        self.addCleanup(
            setattr, Constants, "EVIDENCE_NEVER_PASSED_ON", self.never)

    def load(self, module):
        return importlib.import_module(PACKAGE + "." + module)

    def test_the_rules_are_those_of_the_core_package(self):
        older = self.load("_passed_on")
        self.assertIsNot(passed_on.is_passed_on, older.is_passed_on)
        Constants.EVIDENCE_NEVER_PASSED_ON = self.never
        for key in sorted(self.never) + [
                "header.authorization", "Header.Proxy-Authorization",
                "server.header.authorization", "header.x-authorization",
                "authorization", "header.referer", "Server.Header.Referer",
                "header.x-referer", "query.referer", "header.host", "nodot"]:
            for spelling in (key, key.upper()):
                self.assertEqual(passed_on.is_passed_on(spelling),
                                 older.is_passed_on(spelling), spelling)
                for value in ("/a?q=1?r=2", "?", "/a", b"/a?q=1", 5, None,
                              ["/a?q=1"]):
                    self.assertEqual(
                        passed_on.passed_on_value(spelling, value),
                        older.passed_on_value(spelling, value), spelling)

    def test_the_request_and_the_cache_key_leave_the_evidence_out(self):
        cloud = StandIn([
            "header.host", "query.tac", "header.authorization",
            "header.referer"] + sorted(self.never))
        engine = self.load("cloudrequestengine").CloudRequestEngine({
            "resource_key": "resource_key", "http_client": cloud})
        engine.set_cache(BasicDictionaryCache())
        pipeline = PipelineBuilder({
            "add_javascript_builder": False,
            "use_setheader_properties": False}).add(engine).build()
        self.addCleanup(pipeline.close)
        for value in ("a", "b"):
            data = pipeline.create_flowdata()
            data.evidence.add_from_dict(dict(
                {key: value for key in self.never},
                **{"header.host": "site.example", "query.tac": "1",
                   "header.authorization": value,
                   "header.referer": "/page?" + value}))
            data.process()
        self.assertEqual(
            [{"host": "site.example", "tac": "1", "referer": "/page",
              "resource": "resource_key"}], cloud.data_requests)
