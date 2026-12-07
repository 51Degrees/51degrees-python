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
The native engine is built when a pipeline registers the engine, or by a
data file update that comes before that. Both can happen at once on two
threads, and the data is still loaded only once.
"""

import os
import threading
import time
import unittest

from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_devicedetection_onpremise.devicedetection_onpremise import \
    DeviceDetectionOnPremise as OnPremise

data_file = os.path.join(
    os.path.dirname(__file__), "..", "..", "..", "cxx", "data",
    "device-detection", "51Degrees-LiteV4.1.hash")

# How long each build waits before loading, so that the other thread finds
# the engine missing while this one builds it, when nothing stops it.
BUILD_DELAY_SECONDS = 0.5


@unittest.skipUnless(os.path.isfile(data_file), "The free Lite data file is not in cxx/data. Run ci/fetch-assets.ps1.")
class EngineBuiltOnceTests(unittest.TestCase):

    def test_a_registration_and_an_update_at_once_build_one_engine(self):
        element = OnPremise(
            data_file_path=data_file, licence_keys="", auto_update=False,
            performance_profile="LowMemory")
        builds = []
        build = element.init_engine

        def slow_build():
            builds.append(threading.get_ident())
            time.sleep(BUILD_DELAY_SECONDS)
            build()

        element.init_engine = slow_build
        pipelines = []
        errors = []

        def register():
            try:
                pipelines.append(PipelineBuilder(
                    {"add_javascript_builder": False}).add(element).build())
            except Exception as e:
                errors.append(e)

        def update():
            try:
                element.data_file.refresh()
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=register),
                   threading.Thread(target=update)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        for pipeline in pipelines:
            pipeline.close()

        self.assertEqual([], errors)
        self.assertEqual(1, len(builds))


if __name__ == "__main__":
    unittest.main()
