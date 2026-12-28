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

from fiftyone_pipeline_core.basiclist_evidence_keyfilter import \
    BasicListEvidenceKeyFilter
from fiftyone_pipeline_engines.engine import Engine
from fiftyone_pipeline_core.aspectproperty_value import AspectPropertyValue
from fiftyone_pipeline_core.jsonbundler import WKT_TYPES

from .clouddata import CloudData, CloudRequestFailedService
from .clouddata import \
    OnPremiseMissingPropertyService as CloudMissingPropertyService
from .constants import Constants

import json
import logging
import threading

from fiftyone_pipeline_engines.missingproperty_service import MissingPropertyService

# The logger a cloud engine warns through while no pipeline has given it one.
_LOGGER = logging.getLogger(__name__)

# Why a pipeline with a second CloudRequestEngine is refused.
_ANOTHER_REQUEST_ENGINE = (
    "This cloud engine is already in a pipeline with another Cloud Request "
    "Engine. Its properties come from that Cloud Request Engine, so a "
    "pipeline with a different one is refused. Build another cloud engine "
    "for this pipeline, or use the same Cloud Request Engine in both.")

# The values HumanConfidence can have. Unknown is not one of them.
HUMAN_CONFIDENCE_VALUES = ("High", "Medium", "Low")

# Logged once for each cloud engine given a cache, with the engine's class
# name and data key.
CACHE_IGNORED = (
    "The cloud engine {} ('{}') was given a cache, which it ignores. A cloud "
    "engine accepts no evidence, so there is no key to use in a results "
    "cache. Add the cache to the Cloud Request Engine instead, as the "
    "pipeline builders' cache setting does.")

class OnPremiseMissingPropertyService(MissingPropertyService):

    def check(self, key, flow_element):

        raise Exception('Property ' + key + ' not found in data for element ' + flow_element.datakey + '. Please check that the element and property names are correct.')

class CloudEngine(Engine):

    """!
    This is a template for all 51Degrees cloud engines.
    It requires the 51Degrees cloudRequestEngine to be placed in a
    pipeline before it. It takes that raw JSON response and
    parses it to extract the device part.
    It also uses this data to generate a list of properties.

    """

    def __init__(self):

        super(CloudEngine, self).__init__()

        self.datakey = "CloudEngineBase" # This should be overriden

        # The cloud request engine the property metadata comes from, set
        # when this engine is added to a pipeline, and whether the metadata
        # is final. It is not final until that engine's discovery has
        # completed, so an empty answer from before then is not kept.
        self._request_engine = None
        self._properties_final = False
        self._properties_lock = threading.Lock()

        # Whether set_cache has logged that this engine ignores a cache.
        self._cache_ignored_logged = False
        # Whether to log a key that carries no properties for this engine.
        # Set it False in an engine whose product only comes with some
        # requests.
        self.warns_on_missing_product = True

    def get_evidence_key_filter(self):

        """!
        A cloud engine reads only the cloud request engine's results, so it
        accepts no evidence.
        """

        return BasicListEvidenceKeyFilter([])

    def set_cache(self, cache):

        """!
        Accepted and ignored, so code that gives a cloud engine a cache
        still runs. A cloud engine accepts no evidence, so there is no key
        to use in a cache, as the Cloud Aspect Engine specification says.
        The Cloud Request Engine's cache is keyed on the evidence it sends
        and holds the response this engine reads, so the cache goes there.

        The engine keeps no cache, and logs a warning that says so once,
        however often it is given one. The warning goes to the logger of
        each pipeline the engine is in, or to this module's logger while it
        is in none.

        @type cache: DataKeyedCache
        @param cache: the cache, which is never read or written
        """

        if getattr(self, "_cache_ignored_logged", False):
            return
        self._cache_ignored_logged = True
        message = CACHE_IGNORED.format(type(self).__name__, self.datakey)
        if getattr(self, "pipelines", None):
            self._log("warning", message)
        else:
            _LOGGER.warning(message)

    def _cache_reuses_data(self, cache):

        # process never reads a cache, so each request has data of its own
        # whatever cache the engine holds, and another element may write it.
        return False

    def process(self, flowdata):

        """!
        Process the response with no cache of this engine's own, whatever
        the engine holds, as set_cache says.

        @type flowdata: FlowData
        @param flowdata: FlowData to process
        """

        return self.process_internal(flowdata)

    def _cloud_request_failed(self, flowdata):

        """!
        Whether the CloudRequestEngine raised an error for this FlowData
        and left no response in it.
        """

        if (self._request_engine is None
                or self._request_engine.datakey not in flowdata.errors):
            return False
        for key in (Constants.RESPONSE_DATA_KEY, Constants.OLD_DATA_KEY):
            try:
                if flowdata.get(key) is not None:
                    return False
            except Exception:  # pylint: disable=broad-exception-caught
                pass
        return True

    def _set_failed_request_data(self, flowdata):

        """!
        Where the request to the cloud service failed, give data with no
        values, each property of which says so. An engine with a
        process_internal of its own calls this first.

        @type flowdata: FlowData
        @param flowdata: the FlowData being processed
        @rtype: bool
        @return: whether the request failed, so there is nothing to process
        """

        if not self._cloud_request_failed(flowdata):
            return False
        self._log("info", "The engine with key " + self.datakey + " did "
                  "not process, because the cloud request failed.")
        data = CloudData(self, {})
        data.missing_property_service = CloudRequestFailedService()
        flowdata.set_element_data(data)
        return True

    def on_registration(self, pipeline):
 
        """!
        Callback called when an engine is added to a pipeline
        In this case sets up the properties list for the element from
        data in the CloudRequestEngine

        If the CloudRequestEngine could not fetch the accessible properties
        when it was built, the pipeline is still built and this engine has
        no properties until that engine fetches them on first use.

        The engine may be in several pipelines that share one
        CloudRequestEngine, as its properties are the same in each. A
        pipeline with another CloudRequestEngine is refused.

        @type pipeline: Pipeline
        @param pipeline

        """

        if not "cloud" in pipeline.flow_elements_list:
            raise Exception("CloudRequestEngine needs to be placed before cloud elements in Pipeline")

        request_engine = pipeline.flow_elements_list["cloud"]
        with self._properties_lock:
            if self._request_engine is None:
                self._request_engine = request_engine
                self._properties_final = False
                self.properties = {}
            elif self._request_engine is not request_engine:
                raise Exception(_ANOTHER_REQUEST_ENGINE)
        self._load_properties(pipeline.log)

        # Add a special message to the pipeline
        # when requesting an element that does not exist

        pipeline.element_not_found = self.pipeline_element_not_found

    def get_properties(self):

        """!
        The properties of this engine, taken from the CloudRequestEngine.
        They are empty until that engine's discovery has completed.

        @rtype: dict
        @return: Returns the properties keyed by lower-case name
        """

        self._load_properties(self._log)
        return super(CloudEngine, self).get_properties()

    def _load_properties(self, log):

        """!
        Take this engine's properties from the CloudRequestEngine once its
        discovery has completed, and keep them from then on. Until then
        the properties stay empty and are looked for again on the next
        use, as the Cloud Aspect Engine specification asks.

        @type log: callable
        @param log: takes a level and a message, as Pipeline.log does
        """

        if self._properties_final or self._request_engine is None:
            return

        with self._properties_lock:
            if self._properties_final:
                return
            carried = self._known_properties()
            if carried is None:
                return

            # The accessible properties come from the cloud service for
            # the key in use, a resource key or a licence key, so a section
            # missing from them means that key does not carry the product
            # at all. That is not a configuration error, so the engine has
            # no properties and the missing product is logged here, once.
            if not self.datakey in carried:
                if getattr(self, "warns_on_missing_product", True):
                    log("warning", "The key in use does not include access to any properties under the engine with key " + self.datakey +  " that was added to the pipeline. For more details on resource keys, see our explainer: https://51degrees.com/documentation/_services__cloud__resource_keys.html?utm_source=code&utm_medium=comment&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_cloudrequestengine-src-fiftyone_pipeline_cloudrequestengine-cloudengine.py&utm_term=engine-properties-not-accessible " + "Available engine data keys are: " + str([e for e in carried]))
                self.properties = {}
            else:
                self.properties = carried[self.datakey]

            # Set last, because a reader that finds it set does not wait
            # for the lock.
            self._properties_final = True

    def _known_properties(self):

        """!
        The CloudRequestEngine's accessible properties, or None while its
        discovery has not completed. No request is made.
        """

        engine = self._request_engine
        if not hasattr(engine, "known_flow_element_properties"):
            # An element that stands in for the CloudRequestEngine, such
            # as one in a test, gives its properties directly.
            return engine.flow_element_properties
        return engine.known_flow_element_properties()

    def pipeline_element_not_found(self, element, flowdata):
        """!
        Custom error when an element cannot be found in the pipeline

        @type element: string
        @param element: name of flowelement 
        @type flowdata: flowdata
        @param element: flowdata being processsed 
        @rtype: Exception
        @return: Returns exception

        """

        raise Exception("The key in use does not include access to any properties under " + element +  ". For more details on resource keys, see our explainer: https://51degrees.com/documentation/_services__cloud__resource_keys.html?utm_source=code&utm_medium=comment&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_cloudrequestengine-src-fiftyone_pipeline_cloudrequestengine-cloudengine.py&utm_term=element-properties-not-accessible " + "Available element data keys are: " + str([e for e in flowdata.pipeline.flow_elements_display_list]))


    def _is_property_value(self, key, value):

        """!
        Whether a value the cloud service returned is one the property can
        have. HumanConfidence under derived is only ever one of the values
        the property has, so other text, such as a sealed result,
        is never its value. Every other property takes what is returned.
        """

        if self.datakey != "derived" or key.lower() != "humanconfidence":
            return True
        return isinstance(value, str) and value in HUMAN_CONFIDENCE_VALUES

    def _missing_property_reason(self, key):

        """!
        The reason this engine's data gives for a property it has no value
        for, so a value the property can't have reads as a missing one.
        """

        try:
            CloudMissingPropertyService().check(key, self)
        except Exception as error:  # pylint: disable=broad-exception-caught
            return str(error)
        return None

    @staticmethod
    def _cloud_response(flowdata):

        """!
        The raw JSON the CloudRequestEngine gave, read under
        cloud-response. An element standing in for that engine may keep
        its data under the old key alone, so the old key is read when
        there is nothing under cloud-response.

        @type flowdata: FlowData
        @param flowdata: the FlowData being processed
        @rtype: string
        @return: the JSON text of the cloud service's answer
        """

        try:
            data = flowdata.get(Constants.RESPONSE_DATA_KEY)
        except Exception:
            data = None
        if data is None:
            data = flowdata.get(Constants.OLD_DATA_KEY)
        return data.get("cloud")

    def process_internal(self, flowdata):

        """!
        Process function of a cloud engine.
        This organises and parses data returned from the Cloud Request Engine
        and adds it to the FlowData

        Where the request to the cloud service failed there is nothing to
        process. The CloudRequestEngine has given the error, so this engine
        adds none, and each property of its data says the request failed.

        @type flowdata: FlowData
        @param flowdata: FlowData to process

        """

        if self._set_failed_request_data(flowdata):
            return

        # The CloudRequestEngine has processed first, so its discovery may
        # have completed since this engine last looked.
        self._load_properties(self._log)

        cloud_data = json.loads(self._cloud_response(flowdata))

        # A request made with a licence key only carries the sections it
        # asked for, so a section the key carries can still be absent from
        # one answer. Treat that as no values rather than failing the
        # request, so the other sections stay usable.
        engineData = cloud_data.get(self.datakey, {})

        result = {}

        # A shape in well-known text arrives as an object holding the text.
        # The property list is keyed by the names the cloud service gives,
        # such as Areas, and the response by the same names in lower case.
        wkt_keys = {
            name.lower() for name, meta in self.properties.items()
            if str(meta.get("type", "")).lower() in WKT_TYPES}

        for key, value in engineData.items():

            if (key.lower() in wkt_keys and isinstance(value, dict)
                    and list(value) == ["value"]):
                value = value["value"]

            if key + "nullreason" in engineData:
                result[key] = AspectPropertyValue(no_value_message=engineData[key + "nullreason"])
            elif not self._is_property_value(key, value):
                result[key] = AspectPropertyValue(
                    no_value_message=self._missing_property_reason(key))
            else:
                result[key] = AspectPropertyValue(None, value)

        data = CloudData(self, result)
            
        flowdata.set_element_data(data)
