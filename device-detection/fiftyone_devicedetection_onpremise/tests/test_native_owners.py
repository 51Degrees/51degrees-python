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
The engine's metadata, and the configuration's collection settings,
belong to the object they came from. The engine's evidence keys come
back as a copy the caller owns, so changing them leaves the engine as
it was. Each keeps the
Python object of its owner, so it can still be read after the code that
made it has dropped the owner. The check runs in a new interpreter, so a
crash fails the test rather than ending the test run.
"""

import os
import subprocess
import sys
import unittest

DATA_FILE = os.path.join(
    os.path.dirname(__file__), "..", "..", "..", "cxx", "data",
    "device-detection", "51Degrees-LiteV4.1.hash")

CHECK = "\n".join([
    "import gc, sys",
    "import fiftyone_devicedetection_onpremise"
    ".DeviceDetectionHashEngineModule as module",
    "from fiftyone_devicedetection_onpremise"
    ".devicedetection_onpremise_pipelinebuilder import \\",
    "    DeviceDetectionOnPremisePipelineBuilder as Builder",
    "pipeline = Builder(",
    "    data_file_path=sys.argv[1], licence_keys='', auto_update=False,",
    "    usage_sharing=False, create_temp_data_copy=False,",
    "    settings={'add_javascript_builder': False}).build()",
    "engine = pipeline.get_element('device').engine",
    "metadata = engine.getMetaData()",
    "keys = engine.getKeys()",
    "def read():",
    "    properties = metadata.getProperties()",
    "    return [properties.getSize(), properties.getByIndex(0).getName(),",
    "            len(keys)]",
    "before = read()",
    "count = len(engine.getKeys())",
    "engine.getKeys().append('header.added-by-caller')",
    "unchanged = len(engine.getKeys()) == count",
    "pipeline.close()",
    "del pipeline, engine",
    "gc.collect()",
    "other = [module.VectorStringSwig(['x%d' % i] * 8) for i in range(2000)]",
    "after = read()",
    "print(before == after, len(before), unchanged)",
])


# Two threads make engines from one configuration while two others set
# its indexed properties, so making an engine must lock the
# configuration it copies.
ENGINE_FROM_CHANGED_CONFIG = "\n".join([
    "import sys, threading, time",
    "import fiftyone_devicedetection_onpremise"
    ".DeviceDetectionHashEngineModule as module",
    "config = module.ConfigHashSwig()",
    "config.setLowMemory()",
    "properties = module.RequiredPropertiesConfigSwig(",
    "    module.VectorStringSwig(['IsMobile']))",
    "names = [module.VectorStringSwig(['IsMobile'] * n)",
    "         for n in (0, 400, 1, 800)]",
    "stop = time.time() + 3",
    "errors = []",
    "def change(seed):",
    "    i = seed",
    "    try:",
    "        while time.time() < stop:",
    "            config.setIndexedProperties(names[i % 4])",
    "            i += 1",
    "    except Exception as error:",
    "        errors.append(error)",
    "def make():",
    "    try:",
    "        while time.time() < stop:",
    "            module.EngineHashSwig(sys.argv[1], config, properties)",
    "    except Exception as error:",
    "        errors.append(error)",
    "threads = [threading.Thread(target=change, args=(seed,))",
    "           for seed in range(2)]",
    "threads += [threading.Thread(target=make) for _ in range(2)]",
    "for thread in threads:",
    "    thread.start()",
    "for thread in threads:",
    "    thread.join()",
    "if errors:",
    "    sys.exit(repr(errors))",
    "print('done')",
])


# Six threads serialize one result with one serializer, whose buffer
# each call may grow, with a lock of the caller's around each call.
SHARED_SERIALIZER = "\n".join([
    "import sys, threading, time",
    "import fiftyone_devicedetection_onpremise"
    ".DeviceDetectionHashEngineModule as module",
    "config = module.ConfigHashSwig()",
    "config.setLowMemory()",
    "properties = module.RequiredPropertiesConfigSwig(",
    "    module.VectorStringSwig())",
    "engine = module.EngineHashSwig(sys.argv[1], config, properties)",
    "evidence = module.EvidenceDeviceDetectionSwig()",
    "evidence['header.user-agent'] = 'Mozilla/5.0 (iPhone)'",
    "results = engine.process(evidence)",
    "serializer = module.ResultsHashSerializer(16)",
    "expected = serializer.allValuesJson(results)",
    "lock = threading.Lock()",
    "stop = time.time() + 3",
    "errors = []",
    "def work():",
    "    try:",
    "        while time.time() < stop:",
    "            with lock:",
    "                same = serializer.allValuesJson(results) == expected",
    "            if not same:",
    "                errors.append('changed')",
    "                return",
    "    except Exception as error:",
    "        errors.append(error)",
    "threads = [threading.Thread(target=work) for _ in range(6)]",
    "for thread in threads:",
    "    thread.start()",
    "for thread in threads:",
    "    thread.join()",
    "if errors:",
    "    sys.exit(repr(errors))",
    "print('done')",
])


# A collection setting read from a configuration points into the
# configuration. Set after the configuration is dropped and other
# configurations are made, it must change none of them.
COLLECTION_OWNER = "\n".join([
    "import gc",
    "import fiftyone_devicedetection_onpremise"
    ".DeviceDetectionHashEngineModule as module",
    "strings = module.ConfigHashSwig().getStrings()",
    "gc.collect()",
    "others = [module.ConfigHashSwig() for _ in range(500)]",
    "strings.setCapacity(424242)",
    "print(sum(other.getStrings().getCapacity() == 424242",
    "          for other in others), strings.getCapacity())",
])


class CollectionOwnerTests(unittest.TestCase):

    def test_collection_settings_outlive_their_configuration(self):
        env = dict(os.environ)
        env.pop("PYTHON_GIL", None)
        result = subprocess.run(
            [sys.executable, "-c", COLLECTION_OWNER],
            env=env, capture_output=True, text=True, timeout=300)
        self.assertEqual(0, result.returncode, result.stderr[-2000:])
        self.assertEqual("0 424242", result.stdout.strip())


@unittest.skipUnless(
    os.path.exists(DATA_FILE), "the data file is not in cxx/data")
class NativeOwnersTests(unittest.TestCase):

    def test_metadata_and_keys_outlive_the_closed_pipeline(self):
        env = dict(os.environ)
        env.pop("PYTHON_GIL", None)
        result = subprocess.run(
            [sys.executable, "-c", CHECK, DATA_FILE],
            env=env, capture_output=True, text=True, timeout=300)
        self.assertEqual(0, result.returncode, result.stderr[-2000:])
        self.assertEqual("True 3 True", result.stdout.strip())

    def test_threads_share_a_results_serializer(self):
        env = dict(os.environ)
        env.pop("PYTHON_GIL", None)
        result = subprocess.run(
            [sys.executable, "-c", SHARED_SERIALIZER, DATA_FILE],
            env=env, capture_output=True, text=True, timeout=300)
        self.assertEqual(0, result.returncode, result.stderr[-2000:])
        self.assertEqual("done", result.stdout.strip())

    def test_engines_made_from_a_configuration_others_change(self):
        env = dict(os.environ)
        env.pop("PYTHON_GIL", None)
        result = subprocess.run(
            [sys.executable, "-c", ENGINE_FROM_CHANGED_CONFIG, DATA_FILE],
            env=env, capture_output=True, text=True, timeout=300)
        self.assertEqual(0, result.returncode, result.stderr[-2000:])
        self.assertEqual("done", result.stdout.strip())


if __name__ == "__main__":
    unittest.main()
