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

import os
import unittest

from fiftyone_devicedetection_onpremise.devicedetection_onpremise import DeviceDetectionOnPremise

# The free Lite data file, where cxx/data/get-data-files.ps1 and
# get-data-files.sh download it and where CI links it in.
DATA_FILE = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "cxx",
    "data", "device-detection", "51Degrees-LiteV4.1.hash"))


@unittest.skipUnless(
    os.path.isfile(DATA_FILE),
    "The free Lite data file is not at {0}. Download it with "
    "cxx/data/get-data-files.ps1 or cxx/data/get-data-files.sh, after "
    "'git submodule update --init --recursive'.".format(DATA_FILE))
class GraphOptionTests(unittest.TestCase):
    """
    use_performance_graph and use_predictive_graph reach the native
    configuration as given, False included. Left unset, the native default
    applies, which is the predictive graph alone.
    """

    def graphs(self, **options):
        engine = DeviceDetectionOnPremise(
            data_file_path=DATA_FILE, licence_keys="", auto_update=False,
            create_temp_data_copy=False, **options)
        return (engine.config.getUsePerformanceGraph(),
                engine.config.getUsePredictiveGraph())

    def test_unset_keeps_the_native_default(self):
        self.assertEqual((False, True), self.graphs())

    def test_performance_graph_alone(self):
        self.assertEqual((True, False), self.graphs(
            use_performance_graph=True, use_predictive_graph=False))

    def test_predictive_graph_alone(self):
        self.assertEqual((False, True), self.graphs(
            use_performance_graph=False, use_predictive_graph=True))

    def test_both_graphs(self):
        self.assertEqual((True, True), self.graphs(
            use_performance_graph=True, use_predictive_graph=True))
