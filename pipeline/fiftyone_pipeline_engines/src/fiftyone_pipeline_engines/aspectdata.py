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

from fiftyone_pipeline_core.elementdata import ElementData

from fiftyone_pipeline_engines.missingproperty_service import MissingPropertyService


class AspectData(ElementData):

    """!
    AspectData extends elementData by adding the option of a missing property service
    It also allows properties to be explicitly excluded by a flowElement / engine
    """

    def __init__(self, flow_element):

        """!
        Constructor for element data
        Uses the engine's missing property service, or the default one if
        the engine has none
        
        @type FlowElement: 
        @param FlowElement
            
        """

        self.missing_property_service = getattr(
            flow_element, "missing_property_service", None) \
            or MissingPropertyService()

        super(AspectData, self).__init__(flow_element)


    def get(self, key):

        """!
        get - Get a value (unless in a flowElement's restrictedProperties list)
        If property not found, call the attached missing property service
        @type key: string
        @param key: the key to get
        @rtype mixed
        @return The value stored under the chosen key
        @raise Exception: where the property was left out of the engine's
        restricted properties, saying so, or where the data has no value
        for it, with the message the missing property service gives, or
        where reading the value failed, with the error of that failure
        """

        self._check_readable(key)
        if hasattr(self.flow_element, "restricted_property_keys"):

            if key.lower() not in self.flow_element.restricted_property_keys:
                raise Exception(
                    "Property " + key + " was excluded from " +
                    self.flow_element.datakey)

        # The value is fetched once and that value is returned.
        try:
            if (value := self.get_internal(key)) == None:
                return self.missing_property_service.check(key, self.flow_element)
            else:
                return value

        except Exception as error:
            if self._is_read_failure(error):
                raise
            return self.missing_property_service.check(key, self.flow_element)

    def _is_read_failure(self, error):

        """!
        Whether an error from get_internal is a failure to read a value the
        data has, which get raises as it is. Any other means that the
        property is missing. A class whose reads can fail overrides this.
        @type error: Exception
        @param error: the error get_internal raised
        @rtype: bool
        @return: False, unless a class knows of such an error
        """

        return False
