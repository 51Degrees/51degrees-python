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

from fiftyone_pipeline_engines.aspectdata_dictionary import AspectDataDictionary

from fiftyone_pipeline_engines.missingproperty_service import MissingPropertyService

class OnPremiseMissingPropertyService(MissingPropertyService):

    def check(self, key, flow_element):

        # The properties listed here are the ones the key carries, which is
        # not the same as the ones one answer holds: a request made with a
        # licence key carries only the properties it asked for, so a
        # property can be listed and still be absent. The message names
        # both causes, so the reader checks the right one.
        raise Exception(
            "Property " + key + " not found in data for element "
            + flow_element.datakey + ". Either the key in use does not "
            "include access to this property, or the request was made "
            "with a licence key and the property was not among the "
            "requested_properties. Properties the key carries under "
            + flow_element.datakey + " are "
            + ", ".join(list(flow_element.get_properties().keys()))
            + ". For more details on resource keys, see our explainer: "
            "https://51degrees.com/documentation/_services__cloud__resource_keys.html?utm_source=code&utm_medium=comment&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_cloudrequestengine-src-fiftyone_pipeline_cloudrequestengine-clouddata.py&utm_term=property-not-found")

class CloudRequestFailedService(MissingPropertyService):

    """!
    The reason for every property of a cloud engine when the request to the
    cloud service failed, so there was nothing to give it values from.
    """

    def check(self, key, flow_element):

        raise Exception(
            "Property '" + key + "' not found in data for element '"
            + flow_element.datakey + "'. This is because an upstream cloud "
            "request failed, so no data was available to populate the "
            "property.")

class CloudData(AspectDataDictionary):

    """!
    Extention of AspectData made for retrieving cloud engine results
    """

    def __init__(self, flow_element, contents):
        
        """!
        Constructor for cloud_data
        @type flow_element: FlowElement
        @param flow_element: FlowElement / Engine the data is keyed under
        @type contents: dict
        @param contents: Results from cloud engine's process method
        """

        super(CloudData, self).__init__(flow_element, contents)

        self.missing_property_service = OnPremiseMissingPropertyService()
