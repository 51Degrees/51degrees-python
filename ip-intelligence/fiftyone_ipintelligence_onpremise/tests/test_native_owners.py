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
made it has dropped the owner. An item read from a weighted list is a
copy, so it can still be read after the list's storage is freed. The
check runs in a new interpreter, so a crash fails the test rather than
ending the test run.
"""

import os
import subprocess
import sys
import unittest

DATA_FILE = os.path.join(
    os.path.dirname(__file__), "..", "..", "..", "cxx", "data",
    "ip-intelligence", "51Degrees-IPIV4AsnIpiV41.ipi")

CHECK = "\n".join([
    "import gc, sys",
    "import fiftyone_ipintelligence_onpremise"
    ".IpIntelligenceEngineModule as module",
    "from fiftyone_ipintelligence_onpremise"
    ".ipintelligence_onpremise_pipelinebuilder import \\",
    "    IpIntelligenceOnPremisePipelineBuilder as Builder",
    "pipeline = Builder(",
    "    data_file_path=sys.argv[1], licence_keys='', auto_update=False,",
    "    usage_sharing=False, create_temp_data_copy=False,",
    "    settings={'add_javascript_builder': False}).build()",
    "engine = pipeline.get_element('ip').engine",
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
    "config = module.ConfigIpiSwig()",
    "strings = config.getStrings()",
    "before.append(strings.getCapacity())",
    "del config",
    "evidence = module.EvidenceIpiSwig()",
    "evidence['server.client-ip'] = '8.8.8.8'",
    "results = engine.process(evidence)",
    "items = module.WeightedStringListSwig(",
    "    results.getValuesAsWeightedStringList('AsnName').getValue())",
    "item = items[0]",
    "before.append(item.getValue())",
    "items.swap(module.WeightedStringListSwig())",
    "del results",
    "pipeline.close()",
    "del pipeline, engine",
    "gc.collect()",
    "other = [module.VectorStringSwig(['x%d' % i] * 8) for i in range(2000)]",
    "after = read()",
    "after.append(strings.getCapacity())",
    "after.append(item.getValue())",
    "print(before == after, len(before), unchanged)",
])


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
        self.assertEqual("True 5 True", result.stdout.strip())


if __name__ == "__main__":
    unittest.main()
