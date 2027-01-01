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

from __future__ import absolute_import
from .weighted_cloud_data import WeightedCloudData
from .weighted_cloud_engine import WeightedCloudEngine


class IpIntelligenceCloud(WeightedCloudEngine):
    """!
    The IP Intelligence cloud engine requires the 51Degrees
    cloudRequestEngine to be placed in a pipeline before it.
    It takes that raw JSON response and parses it to extract the
    IP intelligence part. It also uses this data to generate a list
    of properties. Weighted properties (e.g. Mcc) are returned as
    lists of {"value": ..., "weighting": ...} dictionaries, where the
    cloud's raw 0-65535 weighting is normalised to a 0.0-1.0 proportion
    so it matches the on-premise engine. Its data is a WeightedCloudData,
    which gives any property as weighted values.
    """

    _data_class = WeightedCloudData

    def __init__(self):

        super(IpIntelligenceCloud, self).__init__()

        self.datakey = "ip"
