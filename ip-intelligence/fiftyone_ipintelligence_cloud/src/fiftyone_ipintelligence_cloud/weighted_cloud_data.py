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

"""!
The data of the IP Intelligence cloud engine.
"""

from fiftyone_pipeline_cloudrequestengine.clouddata import CloudData
from fiftyone_pipeline_core.aspectproperty_value import AspectPropertyValue


class WeightedCloudData(CloudData):
    """!
    Cloud data that gives any of its properties as weighted values.
    """

    def get_weighted(self, key):

        """!
        Get a property as a list of weighted values, whether or not get
        gives it as one. The list is in the form get gives a weighted
        property in. A property with one value has a list of one, with a
        weighting of 1, as the cloud gives none. A value another element has
        set is given, as get gives it.
        @type key: string
        @param key: The key of the property to retrieve, in any letter case
        @rtype: AspectPropertyValue
        @returns the weighted values, or the reason there are none
        @raise Exception: where the property is missing, as get does
        """

        value = self.get(key)
        if not isinstance(value, AspectPropertyValue):
            value = AspectPropertyValue(value=value)
        if not value.has_value() or self.__is_weighted(value.value()):
            return value
        return AspectPropertyValue(
            value=[{"value": value.value(), "weighting": 1.0}])

    @staticmethod
    def __is_weighted(value):
        return isinstance(value, list) and all(
            isinstance(item, dict) and "weighting" in item for item in value)
