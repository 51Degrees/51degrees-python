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

from .basiclist_evidence_keyfilter import BasicListEvidenceKeyFilter
from .flowelement import FlowElement
from .elementdata_dictionary import ElementDataDictionary
from .elementdata_pool import ElementDataPool
from .messages import Messages

# The start of the name of every property whose value is for a response
# header.
SET_HEADER_PREFIX = "SetHeader"

def header_entries(value):

    """!
    The entries of a header's value, which commas separate, each with any
    spaces around it. A comma in quoted text or in brackets is part of an
    entry.

    @type value: string
    @param value: The value of a header
    @rtype: list
    @return: The entries, which joined with commas give the value
    """

    if not any(character in value for character in '"([{'):
        return value.split(",")

    entries = []
    start = depth = 0
    quoted = escaped = False
    for index, character in enumerate(value):
        if quoted:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                quoted = False
        elif character == '"':
            quoted = True
        elif character in "([{":
            depth += 1
        elif character in ")]}":
            depth -= 1
        elif character == "," and depth <= 0:
            entries.append(value[start:index])
            start = index + 1
    entries.append(value[start:])
    return entries

class SetHeaderElement(FlowElement):

    """!
    Set response headers element class. This is used to get response
    headers based on what the browser supports. For example, newer
    Chrome browsers support the Accept-CH header.

    """

    def __init__(self):

        super(SetHeaderElement, self).__init__()

        self.datakey = "set-headers"

        self.properties = {"responseheaderdictionary" : { "type": "dict"} }

        # A copy of the SetHeader properties of the first Pipeline found to
        # have any, for code that reads them. Processing does not use it.
        self.setheader_properties = {}

        # The SetHeader properties of each Pipeline the element processes
        # for, keyed by the Pipeline, as each Pipeline holds its own
        # elements. Each value is what get_setheader_properties_pipeline
        # returns for that Pipeline. The element already holds each Pipeline
        # it is added to in pipelines, so the keys keep none alive longer.
        self._setheader_properties_by_pipeline = {}

        self.exclude_from_messages = True

        self._element_data_pool = ElementDataPool()

    def get_evidence_key_filter(self):

        """!
        The element reads only the results of other elements, so it accepts
        no evidence.
        """

        return BasicListEvidenceKeyFilter([])

    def process_internal(self, flowdata):
    
        """!
        
        Add the response header dictionary to the FlowData.
        @type flowdata: FlowData
        @param flowdata: A FlowData
    
        """

        # An empty list is built again on the next request while any element
        # has no properties, because a cloud engine has none until the cloud
        # service answers. Once every element has its properties an empty
        # list is final and is kept. Requests that build a list at the same
        # time build the same one, so either may be kept.
        pipeline = flowdata.pipeline
        setheader_properties = self._setheader_properties_by_pipeline.get(
            pipeline)
        if setheader_properties is None:
            setheader_properties = self.get_setheader_properties_pipeline(
                pipeline)
            if setheader_properties or all(
                    flow_element.get_properties()
                    for flow_element in pipeline.flow_elements):
                self._setheader_properties_by_pipeline[pipeline] = (
                    setheader_properties)
            if setheader_properties and not self.setheader_properties:
                self.setheader_properties = {
                    datakey: list(names)
                    for datakey, names in setheader_properties.items()}

        response_headers = self.get_response_header_value(
            flowdata, setheader_properties)

        data = self._element_data_pool.take()
        if data is None:
            data = ElementDataDictionary(self, {})
        data.contents["responseheaderdictionary"] = response_headers

        flowdata.set_element_data(data)

        return

    def get_setheader_properties_pipeline(self, pipeline):
        
        """!
        Get All the properties starting with SetHeader string from pipeline
        
        @param pipeline: A Pipeline object
        @rtype dict
        @return A dictionary object containing SetHeader properties list against flowElement

        """
        
        setHeader_properties_dict = {}

        # Loop over each flowElement in pipeline to check SetHeader properties
        for flow_element in pipeline.flow_elements:

            # Get the properties against the flowElement
            properties = flow_element.get_properties()

            setHeader_element_list = []

            # Loop over each flowElement property
            for propertykey, propertymeta in properties.items():

                # Property keys are in lower case, and only a name that
                # starts with SetHeader is for a response header.
                if propertykey.startswith(SET_HEADER_PREFIX.lower()):
                    name = self._get_property_name(
                        pipeline, flow_element, propertykey, propertymeta)
                    if name is not None:
                        setHeader_element_list.append(name)

            # Add SetHeader element list in dict against flowElement.datakey as key
            if setHeader_element_list:
                setHeader_properties_dict[flow_element.datakey] = setHeader_element_list
        
        return setHeader_properties_dict

    def _get_property_name(
            self, pipeline, flow_element, propertykey, propertymeta):

        # The name in the property's metadata, or where that has none, the key
        # the element itself holds the property under, as get_properties gives
        # the keys in lower case. None where neither says which header it is,
        # so that the other headers are still set.
        if "name" in propertymeta:
            return propertymeta["name"]
        name = next(
            (key for key in getattr(flow_element, "properties", {})
             if key.lower() == propertykey), propertykey)
        try:
            self.get_response_header_name(name)
        except Exception as error:
            pipeline.log("warning", str(error))
            return None
        return name

    def get_response_header_value(self, flowData, setHeader_properties_dict):

        """!
        Get response header value using set header properties from FlowData.
        An entry that several values for one header have is given once.
        
        @type flowdata: FlowData 
        @param flowdata: A processed FlowData object containing setheader properties
        @param setHeader_properties_dict: A processed FlowData object containing setheader properties
        @rtype dict
        @return A dictionary object containing SetHeader properties list against flowElement

        """

        response_headers_dict = {}

        # Loop over all the flowElements to process Set Header properties for User Agent Client Hints
        for element_datakey, setHeader_element_list in setHeader_properties_dict.items():

            # Loop over each setHeader property of the element  
            for setHeader_property in setHeader_element_list:

                # Get response header key to be set in response
                response_header = self.get_response_header_name(setHeader_property)

                # Get SetHeader property value from elementData
                setHeader_value = self.get_property_value(flowData, element_datakey, setHeader_property)

                # Process and Add property in the dict against response header key
                if(response_header in response_headers_dict):
                    response_header_value = response_headers_dict[response_header]
                    if(response_header_value == ""):
                        response_header_value = setHeader_value
                    else:
                        if(setHeader_value != ""):
                            response_header_value = response_header_value + "," + setHeader_value
                    response_headers_dict[response_header] = response_header_value
                else:
                    response_headers_dict[response_header] = setHeader_value

        return {
            response_header: self._without_repeats(value)
            for response_header, value in response_headers_dict.items()}

    @staticmethod
    def _without_repeats(value):

        # The first of each entry, with the spaces it came with.
        entries = {}
        for entry in header_entries(value):
            entries.setdefault(entry.strip(), entry)
        return ",".join(entries.values())

    def get_property_value(self, flowData, element_key, property_key):

        """!
        Try to get the value for the given element and property.
        If the value cannot be found, is null/unknown, or is not text, then
        "" will be returned. The value can be an AspectPropertyValue or text.

        @param flowData: A processed FlowData instance to get the value from.
        @param element_key: Key for the element data to get the value from
        @param property_key: Name of the property to get the value for.
        @rtype String
        @return value or empty string

        """

        value = ""
        
        try:
            # Get the elementData from flowData that contains required property.
            element_data = flowData.get(element_key)
        except Exception:
            # An element that failed has its error logged already.
            flowData.pipeline.log(
                "debug", Messages.ELEMENT_NOT_FOUND.format(element_key))
            return ""

        try:
            property = element_data[property_key.lower()]
        except:
            flowData.pipeline.log(
                "warning",
                Messages.PROPERTY_NOT_FOUND.format(property_key, element_key))
            return ""

        if hasattr(property, "has_value"):
            value = property.value() if property.has_value() else ""
        else:
            value = property

        if not isinstance(value, str) or value == "Unknown":
            value = ""

        return value

    def get_response_header_name(self, property_key):
        
        """!
        The response header a SetHeader property's value is for. The
        property name is SetHeader[Identifier][HeaderName]. The identifier
        may start with either case and has no upper-case letters after its
        first character, so the header name starts at the first upper-case
        letter after that character.

        @param property_key: A property name, such as SetHeaderBrowserAccept-CH
        @rtype String
        @return The response header name, such as Accept-CH

        """

        if not property_key.startswith(SET_HEADER_PREFIX):
            raise Exception(
                Messages.PROPERTY_NOT_SET_HEADER.format(property_key))

        name = property_key[len(SET_HEADER_PREFIX):]

        for index in range(1, len(name)):
            if "A" <= name[index] <= "Z":
                return name[index:]

        # There is no identifier, or no header name after it.
        raise Exception(Messages.WRONG_PROPERTY_FORMAT.format(property_key))
