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

from .cloudengine import CloudEngine


class BrowserDerivedCloud(CloudEngine):

    """!
    Cloud engine for the "browserderived" section of the cloud response,
    whose properties are available as flowdata.browserderived.

    The section is read as every cloud engine reads its own, and each
    property takes its type from the Cloud Request Engine's accessible
    properties. Properties whose metadata gives the JavaScript type are
    the browser tests that come with HumanConfidence. The JSON bundler
    lists those and the client script runs them. The cloud service can
    return any number of them under any names, and none is written here.

    A key without the browserderived product logs no warning, because the
    browser tests only come with a request that names HumanConfidence.
    """

    def __init__(self):
        super(BrowserDerivedCloud, self).__init__()
        self.datakey = "browserderived"
        self.warns_on_missing_product = False
