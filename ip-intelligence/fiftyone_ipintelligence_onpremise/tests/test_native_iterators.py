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
were called on, so a call on a temporary iterator, or an iterator moved
under another name, still reads the right item after the temporary or
the other name is gone. Iterating a vector iterates a copy, so changing
the vector does not reach an iterator already made. The calls that
return an iterator holding no reference to its container are not
wrapped. Each check runs in a new interpreter, so a crash fails the test
rather than ending the test run.
"""

import os
import subprocess
import sys
import unittest

CHECK = "\n".join([
    "import gc",
    "from fiftyone_ipintelligence_onpremise"
    ".IpIntelligenceEngineModule import \\",
    "    EvidenceIpiSwig, VectorStringSwig",
    "evidence = EvidenceIpiSwig()",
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
    "other = held",
    "other += 1",
    "seen.append(other is held)",
    "other -= 1",
    "seen.append(other is held)",
    "del other",
    "seen.append(settle(held).value())",
    "held = evidence.key_iterator()",
    "held.incr()",
    "other = held.__iadd__(1)",
    "del other",
    "seen.append(settle(held).value())",
    "seen.append(settle(vector.iterator().incr()).value())",
    "held = vector.iterator()",
    "held += 2",
    "seen.append(settle(held).value())",
    "held = vector.iterator()",
    "other = held",
    "other += 1",
    "del other",
    "seen.append(settle(held).value())",
    "grown = VectorStringSwig(['a', 'b'])",
    "held = grown.iterator()",
    "for _ in range(3000):",
    "    grown.append('grow')",
    "seen.append(settle(held).value())",
    "looped = VectorStringSwig(['p', 'q'])",
    "items = []",
    "for item in looped:",
    "    items.append(item)",
    "    looped.append('r')",
    "seen.append(items)",
    "print(seen)",
])

MODULE = ('ipintelligence', 'IpIntelligenceEngineModule')

EXPECTED = ("['header.b', 'header.b', 'header.c', 'header.b', 'header.b', "
            "True, True, True, 'header.b', 'header.c', 'y', 'z', 'y', 'a', "
            "['p', 'q']]")

# Calls a vector cannot carry out raise Python errors, and a vector
# assigned into a slice of itself gives what a list gives.
VECTOR_ERRORS = "\n".join([
    "import fiftyone_%s_onpremise.%s as module",
    "Vector = module.VectorStringSwig",
    "out = []",
    "for call in (lambda: Vector().reserve(2 ** 62),",
    "             lambda: Vector().resize(2 ** 62),",
    "             lambda: Vector(2 ** 62)):",
    "    try:",
    "        call()",
    "        out.append('no error')",
    "    except (ValueError, MemoryError) as error:",
    "        out.append(type(error).__name__)",
    "items = ['item %%d ' %% i * 6 for i in range(8)]",
    "for start, end in ((1, 1), (1, 3), (0, 8), (2, 2)):",
    "    vector, expected = Vector(items), list(items)",
    "    vector[start:end] = vector",
    "    expected[start:end] = expected",
    "    out.append(list(vector) == expected)",
    "print(out)",
]) % MODULE

# The calls that are not wrapped, on each container type of the module,
# and erasing a map's item by key, which is.
NOT_WRAPPED = "\n".join([
    "import fiftyone_%s_onpremise.%s as module",
    "found = []",
    "for name in dir(module):",
    "    kind = getattr(module, name)",
    "    if not isinstance(kind, type) or not hasattr(kind, '__len__'):",
    "        continue",
    "    for call in ('begin', 'end', 'rbegin', 'rend', 'find',",
    "                 'lower_bound', 'upper_bound', 'insert'):",
    "        if hasattr(kind, call):",
    "            found.append(name + '.' + call)",
    "    if (hasattr(kind, 'erase')",
    "            and not issubclass(kind, module.MapStringStringSwig)):",
    "        found.append(name + '.erase')",
    "if hasattr(module.SwigPyIterator, 'distance'):",
    "    found.append('SwigPyIterator.distance')",
    "evidence = module.MapStringStringSwig()",
    "evidence['header.a'] = 'value'",
    "evidence['header.b'] = 'value'",
    "evidence.erase('header.a')",
    "try:",
    "    evidence.erase(evidence.iterator())",
    "    found.append('MapStringStringSwig.erase(iterator)')",
    "except TypeError:",
    "    pass",
    "print(found, list(evidence))",
]) % MODULE


class NativeIteratorsTests(unittest.TestCase):

    def run_check(self, check):
        env = dict(os.environ)
        env.pop("PYTHON_GIL", None)
        result = subprocess.run(
            [sys.executable, "-c", check],
            env=env, capture_output=True, text=True, timeout=300)
        self.assertEqual(0, result.returncode, result.stderr[-2000:])
        return result.stdout.strip()

    def test_moved_iterators_read_the_right_item(self):
        self.assertEqual(EXPECTED, self.run_check(CHECK))

    def test_vector_errors_raise_and_self_assignment_copies(self):
        self.assertEqual(
            "['ValueError', 'ValueError', 'ValueError', "
            "True, True, True, True]",
            self.run_check(VECTOR_ERRORS))

    def test_a_list_copies_the_weighted_values_it_is_given(self):
        self.assertEqual(
            "['two', 'two', 'one'] [1.0, 1.0, 1.0] 65535 b'utf8'",
            self.run_check("\n".join([
                "import fiftyone_%s_onpremise.%s as module",
                "value = module.WeightedStringListSwig(1)[0]",
                "value.setValue('one')",
                "value.setShortRawWeight(65535)",
                "values = module.WeightedStringListSwig([value, value])",
                "values.append(value)",
                "value.setValue('two')",
                "values[0:1] = [value]",
                "values.__setslice__(1, 2, (value,))",
                "text = module.WeightedUTF8StringListSwig(1)[0]",
                "text.setValue(module.UTF8StringSwig(list(b'utf8')))",
                "texts = module.WeightedUTF8StringListSwig()",
                "texts.append(text)",
                "text.setValue(module.UTF8StringSwig(list(b'other')))",
                "print([v.getValue() for v in values],",
                "      [v.getWeight() for v in values],",
                "      values[0].getShortRawWeight(),",
                "      bytes(texts[0].getValue()))",
            ]) % MODULE))

    def test_iterators_into_a_container_are_not_wrapped(self):
        self.assertEqual("[] ['header.b']", self.run_check(NOT_WRAPPED))


if __name__ == "__main__":
    unittest.main()
