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

"""Looking an element of a Pipeline up by its data key, in any letter case."""

import unittest

from fiftyone_pipeline_core.flowelement import FlowElement
from fiftyone_pipeline_core.pipeline import Pipeline


class KeyedElement(FlowElement):

    def __init__(self, datakey):
        super(KeyedElement, self).__init__()
        self.datakey = datakey


class GetElementTests(unittest.TestCase):

    def test_an_element_is_found_in_any_case(self):
        element = KeyedElement("MyKey")
        pipeline = Pipeline([element])
        for key in ("MyKey", "mykey", "MYKEY"):
            with self.subTest(key=key):
                self.assertIs(element, pipeline.get_element(key))

    def test_a_key_in_its_own_case_is_found_first(self):
        first, second = KeyedElement("MyKey"), KeyedElement("mykey")
        pipeline = Pipeline([first, second])
        self.assertIs(first, pipeline.get_element("MyKey"))
        self.assertIs(second, pipeline.get_element("mykey"))

    def test_a_key_no_element_has_is_a_key_error(self):
        pipeline = Pipeline([KeyedElement("MyKey")])
        for key in ("other", None):
            with self.subTest(key=key):
                with self.assertRaises(KeyError) as caught:
                    pipeline.get_element(key)
                self.assertEqual((key,), caught.exception.args)


if __name__ == "__main__":
    unittest.main()
