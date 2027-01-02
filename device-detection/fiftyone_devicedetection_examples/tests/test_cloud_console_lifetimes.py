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
Each cloud console example makes one pipeline, makes a FlowData for each
request, and closes every one of them. The examples run against stand-ins for
the cloud service, so these tests need no key and no network.
"""

import unittest
from contextlib import contextmanager
from unittest import mock

from fiftyone_pipeline_core.flowdata import FlowData
from fiftyone_pipeline_core.logger import Logger
from fiftyone_pipeline_core.pipeline import Pipeline

from fiftyone_devicedetection_examples.cloud import gettingstarted_console
from fiftyone_devicedetection_examples.cloud import metadata_console
from fiftyone_devicedetection_examples.cloud import nativemodellookup_console
from fiftyone_devicedetection_examples.cloud import taclookup_console

from . import test_cloud_lookups_without_hardware as hardware
from . import test_cloud_paid_key_note as detection


@contextmanager
def tracked():
    """Keeps every pipeline and FlowData made while it is open, and each
    one that is closed."""
    made, closed = [], []
    make_pipeline, close_pipeline = Pipeline.__init__, Pipeline.close
    make_flowdata, close_flowdata = (
        Pipeline.create_flowdata, FlowData.close)

    def init(self, *args, **kwargs):
        make_pipeline(self, *args, **kwargs)
        made.append(self)

    def create(self):
        flowdata = make_flowdata(self)
        made.append(flowdata)
        return flowdata

    def close_one(self):
        closed.append(self)
        close_pipeline(self)

    def close_data(self):
        closed.append(self)
        close_flowdata(self)

    with mock.patch.object(Pipeline, "__init__", init), \
            mock.patch.object(Pipeline, "create_flowdata", create), \
            mock.patch.object(Pipeline, "close", close_one), \
            mock.patch.object(FlowData, "close", close_data):
        yield made, closed


def assert_all_closed(test, made, closed, flowdata):
    """One pipeline and the number of FlowData given were made, every one
    was closed, and the pipeline last."""
    test.assertEqual(
        1, len([item for item in made if isinstance(item, Pipeline)]))
    test.assertEqual(
        flowdata, len([item for item in made if isinstance(item, FlowData)]))
    for item in made:
        test.assertTrue(
            any(item is other for other in closed),
            f"A {type(item).__name__} was not closed")
    test.assertIsInstance(closed[-1], Pipeline)


def run_metadata():
    metadata_console.MetaDataConsole().run(
        detection.RESOURCE_KEY, Logger(min_level="error"), lambda text: None)


# Each example that detects devices, and how many FlowData it makes.
DETECTIONS = [
    ("gettingstarted_console", detection.run_getting_started,
     len(gettingstarted_console.GettingStartedConsole.EvidenceValues)),
    ("configurator_console", detection.run_configurator, 1),
    ("failuretomatch", detection.run_failure_to_match, 2),
    ("metadata_console", run_metadata, 0),
]

# Each example that looks up devices.
LOOKUPS = [
    ("nativemodellookup_console", nativemodellookup_console.main),
    ("taclookup_console", taclookup_console.main),
]


class CloudConsoleLifetimeTests(unittest.TestCase):

    def test_each_detection_example_closes_what_it_makes(self):
        for name, run, flowdata in DETECTIONS:
            with self.subTest(name), \
                    detection.stand_in_cloud(detection.FREE_PROPERTIES), \
                    tracked() as (made, closed):
                run()
                assert_all_closed(self, made, closed, flowdata)

    def test_each_lookup_example_closes_what_it_makes(self):
        # With no device to list, a lookup returns part way through.
        for name, main in LOOKUPS:
            with self.subTest(name), hardware.stand_in_cloud(
                    accessible_properties=(
                        hardware.ACCESSIBLE_PROPERTIES_WITH_HARDWARE),
                    lookup=hardware.NO_DEVICES) as server, \
                    tracked() as (made, closed):
                _, _, raised = hardware.run_against(server, main)
                self.assertIsNone(raised)
                assert_all_closed(self, made, closed, 2)

    def test_each_lookup_example_closes_its_pipeline_without_the_lookup(self):
        for name, main in LOOKUPS:
            with self.subTest(name), hardware.stand_in_cloud() as server, \
                    tracked() as (made, closed):
                _, _, raised = hardware.run_against(server, main)
                self.assertIsNone(raised)
                assert_all_closed(self, made, closed, 0)


if __name__ == "__main__":
    unittest.main()
