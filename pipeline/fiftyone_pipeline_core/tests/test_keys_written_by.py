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


import unittest

from fiftyone_pipeline_core import pipeline
from fiftyone_pipeline_core.flowdata import keys_written_by


class Element(object):

    """An element as keys_written_by reads it, with only the attributes a
    test gives it."""

    def __init__(self, **attributes):
        for name, value in attributes.items():
            setattr(self, name, value)


class KeysWrittenByTests(unittest.TestCase):

    """The data keys a FlowElement writes, which a FlowData reads when its
    pipeline gives none of its own."""

    def test_own_key_then_shared_keys_in_lower_case_once_each(self):
        element = Element(datakey="Device",
                          shared_data_keys=("Other", "device", "OTHER"))
        self.assertEqual(("device", "other"), keys_written_by(element))

    def test_a_single_shared_key_may_be_text(self):
        element = Element(datakey="a", shared_data_keys="B")
        self.assertEqual(("a", "b"), keys_written_by(element))

    def test_an_empty_key_is_left_out(self):
        element = Element(datakey="", shared_data_keys=("", "b"))
        self.assertEqual(("b",), keys_written_by(element))

    def test_an_element_with_no_data_key_writes_none(self):
        self.assertEqual((), keys_written_by(Element()))

    def test_the_pipeline_module_gives_the_same_function(self):
        self.assertIs(keys_written_by, pipeline.keys_written_by)


if __name__ == "__main__":
    unittest.main()
