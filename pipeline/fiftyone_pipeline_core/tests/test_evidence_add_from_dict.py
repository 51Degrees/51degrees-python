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

"""A caller that gives add_from_dict anything but a dict is told so."""

import unittest

from fiftyone_pipeline_core.pipeline import Pipeline


class AddFromDictTests(unittest.TestCase):

    def test_anything_but_a_dict_is_refused_with_a_clear_message(self):
        for given in (None, "header.user-agent", [("query.a", "b")]):
            with self.subTest(given=given):
                flowdata = Pipeline([]).create_flowdata()
                with self.assertRaises(TypeError) as caught:
                    flowdata.evidence.add_from_dict(given)
                self.assertEqual(
                    "Must pass valid dictionary.", str(caught.exception))
                self.assertEqual({}, flowdata.evidence.get_all())

if __name__ == "__main__":
    unittest.main()
