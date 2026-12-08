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
On a free-threaded build of Python, with no global interpreter lock, two
threads can use one native evidence or results object at once. Processing
rebuilds the evidence's array and reading a value writes into the results, so
without a lock that crashed the process. Each check runs in a new
interpreter, so a crash fails the test rather than ending the test run.
The checks that process evidence or read results run with the GIL off.
The iteration, vector, and configuration checks run on every build of
Python, as iterating while another thread changes the evidence or a
vector crashed with the GIL too.
"""

import os
import subprocess
import sys
import sysconfig
import unittest

FREE_THREADED = sysconfig.get_config_var("Py_GIL_DISABLED") == 1

DATA_FILE = os.path.join(
    os.path.dirname(__file__), "..", "..", "..", "cxx", "data",
    "device-detection", "51Degrees-LiteV4.1.hash")

# The seconds each check runs its threads for.
SECONDS = 3

# The threads that share the object.
THREADS = 8

USER_AGENT = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 "
    "Safari/604.1")

SETUP = "\n".join([
    "import sys, threading, time",
    "from fiftyone_devicedetection_onpremise"
    ".devicedetection_onpremise_pipelinebuilder import \\",
    "    DeviceDetectionOnPremisePipelineBuilder",
    "pipeline = DeviceDetectionOnPremisePipelineBuilder(",
    "    data_file_path=sys.argv[1], licence_keys='', auto_update=False,",
    "    usage_sharing=False, create_temp_data_copy=False,",
    "    settings={'add_javascript_builder': False}).build()",
    "engine = pipeline.get_element('device').engine",
    "stop = time.time() + %d" % SECONDS,
    "def run(work):",
    "    threads = [threading.Thread(target=work) for _ in range(%d)]"
    % THREADS,
    "    for thread in threads:",
    "        thread.start()",
    "    for thread in threads:",
    "        thread.join()",
    "    print('done')",
])

# Every thread processes the one evidence object.
SHARED_EVIDENCE = SETUP + "\n" + "\n".join([
    "from fiftyone_devicedetection_onpremise"
    ".DeviceDetectionHashEngineModule import EvidenceDeviceDetectionSwig",
    "evidence = EvidenceDeviceDetectionSwig()",
    "evidence.__setitem__('header.user-agent', %r)" % USER_AGENT,
    "def work():",
    "    while time.time() < stop:",
    "        engine.process(evidence)",
    "run(work)",
])

# One thread sets, removes and clears the items of the evidence object while
# the others process it.
CHANGED_EVIDENCE = SETUP + "\n" + "\n".join([
    "from fiftyone_devicedetection_onpremise"
    ".DeviceDetectionHashEngineModule import EvidenceDeviceDetectionSwig",
    "evidence = EvidenceDeviceDetectionSwig()",
    "errors = []",
    "def change():",
    "    try:",
    "        while time.time() < stop:",
    "            evidence['header.user-agent'] = %r" % USER_AGENT,
    "            evidence['query.user-agent'] = %r" % USER_AGENT,
    "            evidence.erase('query.user-agent')",
    "            del evidence['header.user-agent']",
    "            evidence['header.user-agent'] = %r" % USER_AGENT,
    "            evidence.clear()",
    "    except Exception as error:",
    "        errors.append(error)",
    "def work():",
    "    while time.time() < stop:",
    "        engine.process(evidence)",
    "changer = threading.Thread(target=change)",
    "changer.start()",
    "run(work)",
    "changer.join()",
    "if errors:",
    "    sys.exit(repr(errors))",
])

# Every thread reads the values of one results object.
SHARED_RESULTS = SETUP + "\n" + "\n".join([
    "flowdata = pipeline.create_flowdata()",
    "flowdata.evidence.add('header.user-agent', %r)" % USER_AGENT,
    "flowdata.process()",
    "device = flowdata.device",
    "names = sorted(pipeline.get_element('device').get_properties())",
    "def work():",
    "    while time.time() < stop:",
    "        for name in names:",
    "            try:",
    "                device.get(name).has_value()",
    "            except Exception:",
    "                pass",
    "run(work)",
])


# Two threads set and clear the items of one evidence object while the others
# iterate it in every way the class iterates. It needs no data file.
ITERATED_EVIDENCE = "\n".join([
    "import sys, threading, time",
    "from fiftyone_devicedetection_onpremise"
    ".DeviceDetectionHashEngineModule import EvidenceDeviceDetectionSwig",
    "evidence = EvidenceDeviceDetectionSwig()",
    "keys = ['header.k%d' % i for i in range(24)]",
    "stop = time.time() + %d" % SECONDS,
    "errors = []",
    "def change(seed):",
    "    i = seed",
    "    try:",
    "        while time.time() < stop:",
    "            for key in keys[i % 3::3]:",
    "                evidence[key] = 'value %d' % i",
    "            if i % 7 == 0:",
    "                evidence.clear()",
    "            i += 1",
    "    except Exception as error:",
    "        errors.append(error)",
    "def iterate():",
    "    try:",
    "        while time.time() < stop:",
    "            for key in evidence:",
    "                pass",
    "            list(iter(evidence))",
    "            list(evidence.iterkeys())",
    "            list(evidence.itervalues())",
    "            list(evidence.iteritems())",
    "            list(evidence.key_iterator())",
    "            list(evidence.value_iterator())",
    "            list(evidence.iterator())",
    "    except Exception as error:",
    "        errors.append(error)",
    "threads = [threading.Thread(target=change, args=(seed,))",
    "           for seed in range(2)]",
    "threads += [threading.Thread(target=iterate) for _ in range(%d)]"
    % (THREADS - 2),
    "for thread in threads:",
    "    thread.start()",
    "for thread in threads:",
    "    thread.join()",
    "if errors:",
    "    sys.exit(repr(errors))",
    "print('done')",
])


# Two threads append to and clear one vector while the others iterate it,
# index and slice it, or assign it into another vector. The items are
# too long to be kept inside the string object, so a change frees memory
# a reader may still use. It needs no data file.
CHANGED_VECTOR = "\n".join([
    "import sys, threading, time",
    "from fiftyone_devicedetection_onpremise"
    ".DeviceDetectionHashEngineModule import VectorStringSwig",
    "vector = VectorStringSwig(['item %d' % i * 4 for i in range(50)])",
    "stop = time.time() + %d" % SECONDS,
    "errors = []",
    "def change(seed):",
    "    i = seed",
    "    try:",
    "        while time.time() < stop:",
    "            vector.append('value %d' % i * 4)",
    "            if len(vector) > 200:",
    "                vector.clear()",
    "            i += 1",
    "    except Exception as error:",
    "        errors.append(error)",
    "def iterate():",
    "    try:",
    "        while time.time() < stop:",
    "            for item in vector:",
    "                pass",
    "    except Exception as error:",
    "        errors.append(error)",
    "def index():",
    "    try:",
    "        while time.time() < stop:",
    "            for index in range(len(vector)):",
    "                try:",
    "                    vector[index]",
    "                except IndexError:",
    "                    pass",
    "            vector[:5]",
    "    except Exception as error:",
    "        errors.append(error)",
    "def assign():",
    "    mine = VectorStringSwig()",
    "    try:",
    "        while time.time() < stop:",
    "            mine[0:len(mine)] = vector",
    "            mine.__setslice__(0, 3, vector)",
    "            VectorStringSwig(vector)",
    "    except Exception as error:",
    "        errors.append(error)",
    "threads = [threading.Thread(target=change, args=(seed,))",
    "           for seed in range(2)]",
    "threads += [threading.Thread(target=read)",
    "            for read in (iterate, index, assign) * 2]",
    "for thread in threads:",
    "    thread.start()",
    "for thread in threads:",
    "    thread.join()",
    "if errors:",
    "    sys.exit(repr(errors))",
    "print('done')",
])

# Two threads change a vector while four assign it into a slice of
# their own vectors. It needs no data file.
ASSIGNED_VECTOR = "\n".join([
    "import sys, threading, time",
    "from fiftyone_devicedetection_onpremise"
    ".DeviceDetectionHashEngineModule import VectorStringSwig",
    "vector = VectorStringSwig(['item %d ' % i * 6 for i in range(50)])",
    "stop = time.time() + %d" % SECONDS,
    "errors = []",
    "def change(seed):",
    "    i = seed",
    "    try:",
    "        while time.time() < stop:",
    "            vector.append('value %d ' % i * 6)",
    "            if len(vector) > 200:",
    "                vector.clear()",
    "            i += 1",
    "    except Exception as error:",
    "        errors.append(error)",
    "def assign():",
    "    mine = VectorStringSwig(['a', 'b', 'c'])",
    "    try:",
    "        while time.time() < stop:",
    "            mine.__setslice__(0, 3, vector)",
    "            mine[0:3] = vector",
    "    except Exception as error:",
    "        errors.append(error)",
    "threads = [threading.Thread(target=change, args=(seed,))",
    "           for seed in range(2)]",
    "threads += [threading.Thread(target=assign) for _ in range(4)]",
    "for thread in threads:",
    "    thread.start()",
    "for thread in threads:",
    "    thread.join()",
    "if errors:",
    "    sys.exit(repr(errors))",
    "print('done')",
])


# Two threads change a vector of names while others pass it to a
# configuration and to required properties, and others read the
# configuration's vectors back. It needs no data file.
CHANGED_CONFIG = "\n".join([
    "import sys, threading, time",
    "from fiftyone_devicedetection_onpremise"
    ".DeviceDetectionHashEngineModule import \\",
    "    VectorStringSwig, RequiredPropertiesConfigSwig, ConfigHashSwig",
    "config = ConfigHashSwig()",
    "names = VectorStringSwig(['name %d ' % i * 6 for i in range(20)])",
    "stop = time.time() + %d" % SECONDS,
    "errors = []",
    "def change(seed):",
    "    i = seed",
    "    try:",
    "        while time.time() < stop:",
    "            names.append('value %d ' % i * 6)",
    "            if len(names) > 60:",
    "                names.clear()",
    "            i += 1",
    "    except Exception as error:",
    "        errors.append(error)",
    "def give():",
    "    try:",
    "        while time.time() < stop:",
    "            config.setTempDirectories(names)",
    "            config.setIndexedProperties(names)",
    "            RequiredPropertiesConfigSwig(names)",
    "    except Exception as error:",
    "        errors.append(error)",
    "def read():",
    "    try:",
    "        while time.time() < stop:",
    "            list(config.getTempDirectories())",
    "            list(config.getIndexedProperties())",
    "    except Exception as error:",
    "        errors.append(error)",
    "threads = [threading.Thread(target=change, args=(seed,))",
    "           for seed in range(2)]",
    "threads += [threading.Thread(target=work)",
    "            for work in (give, read) * 3]",
    "for thread in threads:",
    "    thread.start()",
    "for thread in threads:",
    "    thread.join()",
    "if errors:",
    "    sys.exit(repr(errors))",
    "print('done')",
])


# Six threads use one transform, whose buffer each call resizes and
# writes, with values of many lengths. It needs no data file.
SHARED_TRANSFORM = "\n".join([
    "import sys, threading, time",
    "from fiftyone_devicedetection_onpremise"
    ".DeviceDetectionHashEngineModule import Transform",
    "transform = Transform(16)",
    "stop = time.time() + %d" % SECONDS,
    "errors = []",
    "def work(seed):",
    "    i = seed",
    "    try:",
    "        while time.time() < stop:",
    "            brand = 'brand' * (i % 200)",
    "            transform.fromJsonGHEV(",
    "                '{\"brands\":[{\"brand\":\"%s\",\"version\":\"1\"}],'",
    "                '\"mobile\":false,\"platform\":\"Linux\"}' % brand)",
    "            i += 1",
    "    except Exception as error:",
    "        errors.append(error)",
    "threads = [threading.Thread(target=work, args=(seed,))",
    "           for seed in range(6)]",
    "for thread in threads:",
    "    thread.start()",
    "for thread in threads:",
    "    thread.join()",
    "if errors:",
    "    sys.exit(repr(errors))",
    "print('done')",
])


@unittest.skipUnless(FREE_THREADED, "Python is not a free-threaded build")
class ThreadsShareNativeObjectsTests(unittest.TestCase):

    def run_check(self, check):
        env = dict(os.environ)
        env.pop("PYTHON_GIL", None)
        result = subprocess.run(
            [sys.executable, "-X", "gil=0", "-c", check, DATA_FILE],
            env=env, capture_output=True, text=True, timeout=300)
        self.assertEqual(0, result.returncode, result.stderr[-2000:])
        self.assertEqual("done", result.stdout.strip())

    def test_threads_process_one_evidence_object(self):
        self.run_check(SHARED_EVIDENCE)

    def test_a_thread_changes_the_evidence_others_process(self):
        self.run_check(CHANGED_EVIDENCE)

    def test_threads_read_one_results_object(self):
        self.run_check(SHARED_RESULTS)


class ThreadsIterateNativeEvidenceTests(unittest.TestCase):
    """
    Iterating one evidence object while another thread changes it crashed
    the process with the GIL as well as without it, so this check runs on
    every build of Python, in a new interpreter.
    """

    def run_on_this_build(self, check):
        env = dict(os.environ)
        env.pop("PYTHON_GIL", None)
        result = subprocess.run(
            [sys.executable, "-c", check],
            env=env, capture_output=True, text=True, timeout=300)
        self.assertEqual(0, result.returncode, result.stderr[-2000:])
        self.assertEqual("done", result.stdout.strip())

    def test_threads_iterate_the_evidence_others_change(self):
        self.run_on_this_build(ITERATED_EVIDENCE)

    def test_threads_use_a_vector_others_change(self):
        self.run_on_this_build(CHANGED_VECTOR)

    def test_threads_assign_a_vector_others_change(self):
        self.run_on_this_build(ASSIGNED_VECTOR)

    def test_threads_configure_with_a_vector_others_change(self):
        self.run_on_this_build(CHANGED_CONFIG)

    def test_threads_share_a_transform(self):
        self.run_on_this_build(SHARED_TRANSFORM)


if __name__ == "__main__":
    unittest.main()
