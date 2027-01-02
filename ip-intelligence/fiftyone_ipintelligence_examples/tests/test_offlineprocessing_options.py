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
The offline processing example shows the performance options as comments.
Each one is used here in place of what the example has, to check that the
engine takes it.
"""

import ast
import inspect
import re
import unittest
from pathlib import Path

from fiftyone_ipintelligence.ipintelligence_pipelinebuilder import IpIntelligencePipelineBuilder
from fiftyone_ipintelligence_examples.example_utils import ExampleUtils
from fiftyone_ipintelligence_examples.onpremise import offlineprocessing
from fiftyone_ipintelligence_onpremise.ipintelligence_onpremise import IpIntelligenceOnPremise
from fiftyone_ipintelligence_shared.example_constants import ASN_DATAFILE_NAME

DATA_FILE = ExampleUtils.find_file(ASN_DATAFILE_NAME)

SOURCE = Path(offlineprocessing.__file__).read_text(encoding="utf-8")

# A setting shown as a comment, such as '# drift = 0,'.
SHOWN = [
    (name, ast.literal_eval(value)) for name, value in
    re.findall(r"^ +# (\w+) = (.+),$", SOURCE, re.MULTILINE)]


class OfflineProcessingOptionsTests(unittest.TestCase):

    def test_every_profile_is_shown(self):
        self.assertIn('\n            performance_profile = "LowMemory",', SOURCE)
        self.assertEqual(
            [("performance_profile", profile) for profile in (
                "Balanced", "BalancedTemp", "HighPerformance",
                "MaxPerformance")],
            sorted(SHOWN))
        self.assertIn(
            "performance_profile",
            inspect.signature(IpIntelligenceOnPremise.__init__).parameters)

    @unittest.skipUnless(DATA_FILE, "The free ASN data file was not found.")
    def test_each_profile_shown_can_be_used(self):
        self.assertTrue(SHOWN)
        for name, value in SHOWN:
            with self.subTest(value), IpIntelligencePipelineBuilder(
                    data_file_path=DATA_FILE, usage_sharing=False,
                    auto_update=False, licence_keys="",
                    **{name: value}).build() as pipeline, \
                    pipeline.create_flowdata() as flowdata:
                flowdata.evidence.add("query.client-ip", "8.8.8.8")
                flowdata.process()
                self.assertTrue(flowdata.ip.asnname.has_value())


if __name__ == "__main__":
    unittest.main()
