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
The iterators of a native evidence object, and of the module's vectors,
on one thread. incr, decr, advance, +=, and -= return the iterator they
were called on, so a call on a temporary iterator, or a held iterator
moved with += or -=, still reads the right item after the temporary is
gone. Each check runs in a new interpreter, so a crash fails the test
rather than ending the test run.
"""

import subprocess
import sys
import unittest

CHECK = "\n".join([
    "import gc",
    "from fiftyone_devicedetection_onpremise"
    ".DeviceDetectionHashEngineModule import \\",
    "    EvidenceDeviceDetectionSwig, VectorStringSwig",
    "evidence = EvidenceDeviceDetectionSwig()",
    "for key in ('header.a', 'header.b', 'header.c'):",
    "    evidence[key] = 'value'",
    "vector = VectorStringSwig(['x', 'y', 'z'])",
    "def settle(iterator):",
    "    gc.collect()",
    "    other = [evidence.key_iterator() for _ in range(1000)]",
    "    other += [vector.iterator() for _ in range(1000)]",
    "    return iterator",
    "seen = []",
    "seen.append(settle(evidence.key_iterator().incr()).value())",
    "seen.append(settle(evidence.key_iterator().incr(2).decr()).value())",
    "seen.append(settle(evidence.key_iterator().advance(2)).value())",
    "held = evidence.key_iterator()",
    "held += 1",
    "seen.append(settle(held).value())",
    "held = evidence.key_iterator()",
    "held.incr(2)",
    "held -= 1",
    "seen.append(settle(held).value())",
    "held = evidence.key_iterator()",
    "seen.append(held.incr() is held and held.decr() is held",
    "            and held.advance(1) is held)",
    "seen.append(settle(vector.iterator().incr()).value())",
    "held = vector.iterator()",
    "held += 2",
    "seen.append(settle(held).value())",
    "print(seen)",
])

EXPECTED = ("['header.b', 'header.b', 'header.c', 'header.b', 'header.b', "
            "True, 'y', 'z']")


class NativeIteratorsTests(unittest.TestCase):

    def test_moved_iterators_read_the_right_item(self):
        result = subprocess.run(
            [sys.executable, "-c", CHECK],
            capture_output=True, text=True, timeout=300)
        self.assertEqual(0, result.returncode, result.stderr[-2000:])
        self.assertEqual(EXPECTED, result.stdout.strip())


if __name__ == "__main__":
    unittest.main()
