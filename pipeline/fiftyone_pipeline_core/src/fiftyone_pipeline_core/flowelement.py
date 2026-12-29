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

from .basiclist_evidence_keyfilter import BasicListEvidenceKeyFilter
from .elementdata_pool import ElementDataPool


def cache_reuses_data(cache):

    """!
    Whether a results cache gives one instance of the data it holds to more
    than one request, being true for any cache but None and one whose
    gives_copies is true, which stores a copy of each value and gives each
    request a copy of its own.

    @param cache: The cache, or None
    @rtype: bool
    @return: True if the cache gives one instance to several requests
    """

    return cache is not None and not getattr(cache, "gives_copies", False)


class FlowElement(object):

    """!
    A FlowElement is placed inside a Pipeline
    It receives Evidence via a FlowData object
    It uses this to optionally create ElementData on the FlowData
    Any errors in processing are caught in the FlowData's errors object

    """

    # The data keys of other elements' ElementData that this element
    # shares, so it may set values in that data with FlowData.set_value
    # while it processes, as the thread safety page of the specification
    # allows. A class default, so an element whose constructor does not
    # call this one shares nothing too.
    shared_data_keys = ()

    def __init__(self):

        """!
        List of Pipelines the FlowElement has been added to 

        """
        self.pipelines = []
        self.properties = {}
        self.datakey = ""

        # Allow elements to be excluded from messages listing
        # all flowelements. For system elements like the JavaScriptBuilder
        
        self.exclude_from_messages = False

    def process(self, flowdata):

        """!
        Function for getting the FlowElement's EvidenceKeyFilter
        Used by the filterEvidence method

        @type flowdata: FlowData
        @param flowdata: FlowData to be processed

        @rtype: mixed
        @return: Returns whatever the self.processInternal method is set to return

        """

        return self.process_internal(flowdata)

    def on_registration(self, pipeline):

        """!
        Function called when an element is added to the pipeline. 
        Used for example, for elements that depend on other elements in a pipeline

        @type pipeline: Pipeline
        @param pipeline: Pipeline the element has been added to

        """

        pass

    def reuses_element_data(self):

        """!
        Whether the element can give one instance of its ElementData to
        more than one FlowData, as an engine with a results cache does. No
        other element may then write that data, so a Pipeline is not built
        where another element names this element's data key in its
        shared_data_keys. This is true where the element holds a cache as
        its cache attribute, unless the cache's gives_copies is true.

        @rtype: bool
        @return: True if one instance of the data can reach several
        FlowData

        """

        return cache_reuses_data(getattr(self, "cache", None))

    def hold_cache(self):

        """!
        Called by a Pipeline before its last check of its elements, so that
        an element that reads a results cache holds the one it has now, and
        reads no other until one is given to it by its own checked way.
        This element reads no cache, so it holds nothing.

        @rtype: bool
        @return: True if the element now holds a cache it did not hold
        before, which release_cache lets go

        """

        return False

    def release_cache(self):

        """!
        Called by a Pipeline that is not made, to let go the cache it made
        the element hold with hold_cache. This element holds none.

        """

        pass

    def element_data_keys(self):

        """!
        The data keys the element's ElementData is held under in a FlowData,
        being its data key. An element that also puts the same instance
        under another key overrides this to name it, so the checks of a
        cache see an element that writes the data under that key.

        @rtype: tuple
        @return: The data keys
        """

        return (self.datakey,)

    def close(self):

        """!
        Release the resources the element holds. The pipeline calls this
        when it is closed. This element holds none, and elements that hold
        native data or threads override it.

        """

        pass

    def get_element_data_pool(self):

        """!
        The ElementDataPool this element takes its ElementData from, which
        FlowData.close() gives each instance back to. An element that keeps
        one holds it as _element_data_pool. Anything else held under that
        name, such as an attribute of a user's own element, is not a pool.

        @rtype: ElementDataPool
        @return: the pool, or None when the element keeps none

        """

        pool = getattr(self, "_element_data_pool", None)
        return pool if isinstance(pool, ElementDataPool) else None

    def get_evidence_key_filter(self):

        """!
        The evidence this element accepts. An element overrides this to name
        the evidence that can change its results. One that does not accepts
        no evidence, so it never widens what the pipeline keeps.

        @rtype: EvidenceKeyFilter
        @return: Returns an EvidenceKeyFilter

        """

        return BasicListEvidenceKeyFilter([])

    def filter_evidence(self, flowdata):

        """!
        Filter FlowData evidence using the FlowElement's EvidenceKeyFilter

        @type flowdata: FlowData
        @param flowdata: a FlowData that has some Evidence set

        @rtype: dict
        @return: Returns a dictionary of evidence that has passed the filter

        """

        filter = self.get_evidence_key_filter()

        return filter.filter_evidence(flowdata.evidence.get_all())

    def filter_evidence_key(self, key):

        """!
        Filter FlowData.evidence using the flowElement's EvidenceKeyFilter
        with the property key of evidence of interest.

        @type key: string
        @param key: the property key being sought within FlowData.evidence

        @rtype: dict
        @return: Returns a dictionary containing the property key and the evidence related to it as its value

        """

        filter = self.get_evidence_key_filter()

        return filter.filter_evidence_key(key)

    def process_internal(self, flowdata):

        """!
        The method behind FlowElement.Process - it is called by the process() function.
        It is usually overridden by specific flowElements to do their core work.

        @type flowdata: FlowData
        @param flowdata: FlowData to be processed

        @rtype: bool
        @return: Returns True

        """

        return True

    def get_properties(self):

        """!
        Get the FlowElement.properties of a FlowElement.
        
        This is usually overridden by specific flowElements.

        @rtype: DataPropertyDictionary
        @return: Returns dictionary of the FlowElement's properties

        """

        return {k.lower(): v for k, v in self.properties.items()}

    def error_log_text(self, text, flowdata, error):
        """!
        The text kept and logged about an error of any element of the
        Pipeline. An element can change it here.

        @type text: string
        @param text: the traceback of the error, or the text set_error was
        given
        @type flowdata: FlowData
        @param flowdata: the FlowData the error is recorded on
        @type error: Exception
        @param error: the error, or None where the text is part of another
        log entry about the request
        @rtype: string
        @return: the text to keep and log
        """

        return text

    def _log(self, level, message):
        if self.pipelines:
            for pipeline in self.pipelines:
                pipeline.log(level, message)