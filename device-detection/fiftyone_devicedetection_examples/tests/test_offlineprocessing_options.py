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
engine takes it, and that those said to be the defaults are.
"""

import ast
import inspect
import re
import unittest
from pathlib import Path

from fiftyone_devicedetection.devicedetection_pipelinebuilder import DeviceDetectionPipelineBuilder
from fiftyone_devicedetection_examples.example_utils import ExampleUtils
from fiftyone_devicedetection_examples.onpremise import offlineprocessing
from fiftyone_devicedetection_onpremise.devicedetection_onpremise import DeviceDetectionOnPremise
from fiftyone_devicedetection_shared.example_constants import LITE_DATAFILE_NAME

DATA_FILE = ExampleUtils.find_file(LITE_DATAFILE_NAME)

SOURCE = Path(offlineprocessing.__file__).read_text(encoding="utf-8")

# A setting shown as a comment, such as '# drift = 0,'.
SHOWN = [
    (name, ast.literal_eval(value)) for name, value in
    re.findall(r"^ +# (\w+) = (.+),$", SOURCE, re.MULTILINE)]

# The options the example says it shows with their defaults.
DEFAULTS = {
    "use_performance_graph": "getUsePerformanceGraph",
    "use_predictive_graph": "getUsePredictiveGraph",
    "difference": "getDifference",
    "drift": "getDrift",
}


class OfflineProcessingOptionsTests(unittest.TestCase):

    def test_every_profile_and_option_is_shown(self):
        self.assertIn('\n            performance_profile = "LowMemory",', SOURCE)
        self.assertEqual(
            ["Balanced", "BalancedTemp", "HighPerformance", "MaxPerformance"],
            sorted(value for name, value in SHOWN
                   if name == "performance_profile"))
        self.assertEqual(
            set(DEFAULTS) | {"performance_profile"},
            {name for name, _ in SHOWN})

    def test_each_option_shown_is_one_the_engine_has(self):
        self.assertTrue(SHOWN)
        parameters = inspect.signature(
            DeviceDetectionOnPremise.__init__).parameters
        for name, _ in SHOWN:
            self.assertIn(name, parameters)

    @unittest.skipUnless(DATA_FILE, "The free Lite data file was not found.")
    def test_each_option_shown_can_be_used(self):
        self.assertTrue(SHOWN)
        for name, value in SHOWN:
            settings = {"performance_profile": "LowMemory", name: value}
            with self.subTest(name, value=value), \
                    DeviceDetectionPipelineBuilder(
                        data_file_path=DATA_FILE, usage_sharing=False,
                        auto_update=False, licence_keys="",
                        **settings).build() as pipeline, \
                    pipeline.create_flowdata() as flowdata:
                flowdata.evidence.add(
                    "header.user-agent",
                    "Mozilla/5.0 (iPhone; CPU iPhone OS 14_6 like Mac OS X) "
                    "AppleWebKit/605.1.15 (KHTML, like Gecko) "
                    "Version/14.0.3 Mobile/15E148 Safari/604.1")
                flowdata.process()
                self.assertTrue(flowdata.device.ismobile.value())

    @unittest.skipUnless(DATA_FILE, "The free Lite data file was not found.")
    def test_the_defaults_shown_are_the_defaults(self):
        shown = dict(SHOWN)
        engine = DeviceDetectionOnPremise(
            data_file_path=DATA_FILE, performance_profile="LowMemory")
        self.addCleanup(engine.close)
        for name, getter in DEFAULTS.items():
            with self.subTest(name):
                self.assertEqual(shown[name], getattr(engine.config, getter)())


if __name__ == "__main__":
    unittest.main()
