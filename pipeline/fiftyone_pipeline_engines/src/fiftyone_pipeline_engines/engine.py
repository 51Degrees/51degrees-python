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

from fiftyone_pipeline_core.flowelement import FlowElement, cache_reuses_data
from fiftyone_pipeline_core.pipeline import (
    check_shared_data_writer, shared_data_lock)
from fiftyone_pipeline_engines.datafile_update_service import DataFileUpdateService

import json

# What an engine holds as its cache before any pipeline has made it hold
# one.
_NOT_HELD = object()


class Engine(FlowElement):

    """!
    
    An engine is an extension of the FlowElement class that adds
    extra functionality

    """

    # An engine refuses a cache given once it is in a Pipeline where another
    # element writes its data, as set_cache says. A Pipeline with such an
    # element is not built around an engine that takes a cache without
    # saying this.
    refuses_later_cache = True

    
    def __init__(self, data_file = None):

        """!
        Constructor for an engine

        """

        self.data_file = data_file

        super(Engine, self).__init__()
    
    def set_cache(self, cache):

        """!
        Add a cache to an engine, as assigning the cache attribute does.
        Where another element writes the engine's data, by naming its data
        key in shared_data_keys, the engine takes only a cache that gives
        each request a copy of its own, one whose gives_copies is true. A
        pipeline with such an element is not built while the engine has
        another cache, and the engine refuses another cache once it is in
        such a pipeline, leaving the cache it had. None removes the cache.
        @type cache: DataKeyedCache
        @param cache: Cache with get and set methods, or None for no cache
        @raise ValueError: if the engine is in a pipeline where another
        element writes its data and the cache does not give copies

        """

        self.cache = cache

    def __setattr__(self, name, value):

        # The cache is checked here, rather than in a property, so that a
        # subclass that defines cache at class level is checked too. The
        # check and the store hold the lock a build holds, and an engine in
        # a pipeline holds the cache given.
        if name != "cache":
            super(Engine, self).__setattr__(name, value)
            return
        with shared_data_lock:
            if self._cache_reuses_data(value):
                for pipeline in getattr(self, "pipelines", ()):
                    check_shared_data_writer(
                        self, pipeline.flow_elements,
                        pipeline.keys_written_by,
                        pipeline.data_keys_held_by)
            super(Engine, self).__setattr__(name, value)
            if self.__dict__.get("_held_cache", _NOT_HELD) is not _NOT_HELD:
                super(Engine, self).__setattr__("_held_cache", value)

    def __delattr__(self, name):

        # Removing the cache of an engine a pipeline has made hold one
        # leaves it with no cache, whatever a class holds.
        with shared_data_lock:
            held = self.__dict__.get("_held_cache", _NOT_HELD)
            if name != "cache" or held is _NOT_HELD:
                super(Engine, self).__delattr__(name)
                return
            self.__dict__.pop("cache", None)
            super(Engine, self).__setattr__("_held_cache", None)

    def hold_cache(self):

        """!
        Hold the cache the engine has now, being the one it was given or
        one a class of it holds, so that it reads no other. A pipeline calls
        this before its last check of its elements, which then reads the
        cache held. A cache given to the engine afterwards is checked and
        held, and one given to a class is not read.

        @rtype: bool
        @return: True if the engine held no cache before

        """

        if self.__dict__.get("_held_cache", _NOT_HELD) is not _NOT_HELD:
            return False
        super(Engine, self).__setattr__("_held_cache", self.cache_in_use())
        return True

    def release_cache(self):

        """!
        Let go the cache hold_cache held, for a pipeline that is not made,
        so the engine reads its cache as before.

        """

        self.__dict__.pop("_held_cache", None)

    def cache_in_use(self):

        """!
        The cache the engine reads as it processes. Once a pipeline has
        made the engine hold its cache, that is the one held. Before, it is
        the one the engine was given or one a class of it holds.

        @rtype: DataKeyedCache
        @return: The cache, or None for no cache

        """

        held = self.__dict__.get("_held_cache", _NOT_HELD)
        if held is not _NOT_HELD:
            return held
        return getattr(self, "cache", None)

    def reuses_element_data(self):

        """!
        Whether the engine's cache can give one instance of its data to
        more than one FlowData, being true where it has a cache that does
        not give copies.

        @rtype: bool
        @return: True if one instance of the data can reach several
        FlowData

        """

        return self._cache_reuses_data(self.cache_in_use())

    def _cache_reuses_data(self, cache):

        # Whether processing with this cache would give one instance of the
        # engine's data to more than one FlowData. An engine whose process
        # never reads its cache overrides this.
        return cache_reuses_data(cache)


    def set_restricted_properties(self, properties_list):

        """!
        Add a subset of properties
        
        @type properties_list: string[] 
        @param properties_list: An array of properties to include
        
        """
 
        self.restricted_properties = properties_list
        # Names in lower case, as property names are compared ignoring case.
        self.restricted_property_keys = {
            name.lower() for name in properties_list}


    def is_cacheable(self, data):

        """!
        Whether a result may be stored in the cache and served from it. A
        result that holds a value created for the one request that asked for
        it must not be, so an engine whose results can hold one overrides
        this.

        @type data: ElementData
        @param data: A result the engine has just made, or one found in the
        cache

        @rtype: bool
        @return: True if the result may be stored and served

        """

        return True

    def _cache_key(self, flowdata):

        """!
        The cache key for a flowdata, made from the evidence this engine
        accepts. Each key is put in lower case and the keys are sorted, so
        neither the order the evidence was added in nor the letter case of
        its keys changes the cache key. Values are kept as they are, because
        values that differ in case are different evidence.

        @type flowdata: FlowData
        @param flowdata: The flowdata whose evidence makes the key

        @rtype: string
        @return: The cache key

        """

        evidence = {
            str(key).lower(): value
            for key, value in self.filter_evidence(flowdata).items()}

        return json.dumps({key: evidence[key] for key in sorted(evidence)})

    def in_cache(self, flowdata):

        """!
        A method to check if a flowdata's evidence is in the cache. An entry
        the engine may not serve, because it holds a value created for the
        one request that asked for it, counts as a miss and is left where it
        is, so the engine processes the flowdata as if nothing was there.

        @type FlowData: FlowData
        @param FlowData:

        @rtype: bool
        @return: True or false: a flowdata's evidence is in the cache

        """

        cacheKey = self._cache_key(flowdata)

        cached = self.cache_in_use().get_cache_value(cacheKey)

        if cached is not None and self.is_cacheable(cached):
            flowdata.set_element_data(cached)

            return True
        else:
            return False
  
  
    """!
    
    Function called to refresh the engine with a new datafile
    @type identifier: string
    @param identifier: identifier of the datafile
    
    """
    def refresh(self, identifier):
        pass

    def process(self, flowdata):

        """!
        
        Engine's core process function.
        Calls specific overriden processInternal methods but wraps it in a cache check
        and a cache put
        
        @type flowdata: FlowData
        @param flowdata:
        
        """

        cache = self.cache_in_use()
        if cache is not None:

            if self.in_cache(flowdata):
                return True
            else:
                self.process_internal(flowdata)
                data = flowdata.get(flowdata.data_key_of(self))
                if self.is_cacheable(data):
                    cacheKey = self._cache_key(flowdata)
                    cache.set_cache_value(cacheKey, data)

        else:

            self.process_internal(flowdata)

    def on_registration(self, pipeline):

        """!
        
        Called when an engine is registered with a pipeline 
        and if there is a data file, a data file update service is attached to the parent pipeline.
        The data file is registered with the update service of the first
        pipeline only, so an engine in several pipelines has its data file
        checked, downloaded and refreshed once.
        An error from the update on start-up is passed on with the data file
        unregistered, so no check is left running for a Pipeline that was
        never made.
        @type pipeline: Pipeline
        @param pipeline: The pipeline the engine has been attached to

        """

        if(self.data_file):
            if not hasattr(pipeline, "data_file_update_service"):
                pipeline.data_file_update_service = DataFileUpdateService(pipeline)
            if not getattr(self.data_file, "registered", False):
                service = pipeline.data_file_update_service
                try:
                    service.register_data_file(self.data_file)
                except Exception:
                    # The Pipeline is not made, so close() could not reach
                    # this service. Cancel the check already scheduled.
                    service.unregister_data_file(self.data_file)
                    raise

    def close(self):

        """!

        Stop the checks and updates of the engine's data file, whose timers
        would otherwise keep the engine alive. Engines that hold native data
        release it as well.

        """

        if self.data_file:
            for pipeline in self.pipelines:
                service = getattr(pipeline, "data_file_update_service", None)
                if service is not None:
                    service.unregister_data_file(self.data_file)

    def register_data_file(self, data_file):

        """!
        
        Register a data_file of the DataFile class with the engine
        @type data_file: DataFile
        @param data_file: DataFile (such as for an on premise engine)
        
        """
        
        self.data_file = data_file
