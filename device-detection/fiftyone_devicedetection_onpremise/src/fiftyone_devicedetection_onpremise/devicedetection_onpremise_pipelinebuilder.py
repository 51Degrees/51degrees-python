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
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from .devicedetection_onpremise import DeviceDetectionOnPremise
from fiftyone_devicedetection_shared.utils import merge_two_dicts

from fiftyone_pipeline_engines_fiftyone.share_usage import ShareUsage

class DeviceDetectionOnPremisePipelineBuilder(PipelineBuilder):
    """!
    The Device Detection Pipeline Builder allows you to easily
    Construct a pipeline containing the device detection cloud engine

    Internal function for getting evidence keys used by cloud engines
    
    """
    def __init__(self, settings = None, usage_sharing = True, **kwargs):

        """!

        Constructor for Device Detection Pipeline Builder
        Depending on parameters passed through, builds a pipeline
        with either the cloud or on premise device detection engines

        General pipeline settings:

        @type javascript_builder_settings: dict
        @param javascript_builder_settings: parameters for the pipeline's JavaScript builder to populate additional evidence from the clientside.
            - obj_name: the name of the client side object 
            with the JavaScript properties in it ('fod' by default)
            - protocol: The protocol ("http" or "https") used by 
            the client side callback url. This can be overridden 
            with header.protocol evidence
            - host The host of the client side callback url. 
            This can be overridden with header.host evidence.
            - endpoint The endpoint of the client side callback url
            * enable_cookies - whether cookies should be enabled
            * minify: Whether to minify the JavaScript
        @type cache: Cache
        @param cache: Not supported by the on-premise engine. Supplying one raises an exception
        class

        Cloud Engine Settings:

        @type resource_key: string
        @param resource_key: the 51Degrees cloud resource key

        On Premise Engine Settings

        @type usage_sharing : bool
        @param usage_sharing : Whether to enable usage sharing if using the
        on premise engine. The usage sharing element runs last.
        @type data_file_path: string
        @param data_file_path: path to the data file
        @type auto_update: bool
        @param auto_update: whether to automatically update the datafile when required
        @type restricted_properties: list
        @param restricted_properties: List of property keys to limit the engine to
        @type license_keys: string
        @param licence_keys: licence keys to use for the data file update service.
        Needed only when auto_update or update_on_start is on with the default
        data_update_url, and the engine refuses to build without one then. The
        file system watcher needs no key.
        @type download: bool
        @param download: whether to download the datafile or keep it in memory when it is returned from the datafile update service
        @type max_matched_useragent_length: int
        @param max_matched_useragent_length: Limit in bytes on the length of
        a single header such as User-Agent, of a pseudo header including the
        separators between its values, and of the matched User-Agent. A value
        longer than the limit is ignored and detection moves on to the next
        header. The limit applies whether or not update_matched_useragent is
        on. Left unset, the native default of 500 applies. A larger limit
        raises the memory each set of results holds.
        @type update_matched_useragent: bool
        @param update_matched_useragent: True if the detection should record
        the matched characters from the target User-Agent, which the
        UserAgents property returns. On by default, as the native code sets
        it. Set it to False when UserAgents is not needed, which saves
        recording the characters.
        @type drift: int
        @param drift: Set maximum drift in hash position to allow when processing HTTP headers
        @type difference: int
        @param difference: set the maximum difference to allow when processing HTTP headers. The difference is the difference in hash value between the hash that was found, and the hash that is being searched for. By default this is 0.
        @type allow_unmatched : bool
        @param allow_unmatched:  True if there should be at least one matched node in order for the results to be considered valid. By default, this is false
        @type performance_profile: string
        @param performance_profile: options are: LowMemory, MaxPerformance,
        Balanced, BalancedTemp, HighPerformance. Balanced by default, as in
        the native code.
        @type reuse_temp_file: bool
        @param reuse_temp_file: Indicates that an existing temp file may be used. This should be selected if multiple instances wish to use the same file to prevent high disk usage.
        @type concurrency: int
        @param concurrency: defaults to the number of cpus in the machine
        @type update_on_start : bool
        @param update_on_start : When this is set to true the datafile is updated / downloaded immediately on initialisation. This is useful if no initial datafile is present.
        @type file_system_watcher: bool
        @param file_system_watcher: whether to check the datafile's path for changes and update the connected FlowElement's data 
        @type polling_interval: int
        @param polling_interval: How often to poll for updates to the datafile (minutes)
        @type update_time_maximum_randomisation : int
        @param update_time_maximum_randomisation :
        Maximum randomisation offset in seconds to polling time interval
        @type data_update_verify_md5 : bool
        @type create_temp_data_copy: bool
        @param create_temp_data_copy: whether the engine works from a temporary copy of the data file, rather than the data file itself. It always does when auto_update is on
        @type temp_directory: string
        @param temp_directory: folder for the temporary copy of the data file and for a download until it replaces the data file. Left unset, the copy is made in the process's working directory, and the download is in the operating system's default folder
        @type verify_if_modified_since: bool
        @param verify_if_modified_since: whether a request for an update sends the date of the data in use in an If-Modified-Since header, so that data which is no newer isn't downloaded
        @type indexed_properties: list
        @param indexed_properties: names of the properties, such as TAC and NativeModel, whose values are indexed when the data loads, so that the engine's get_profile_ids_for_property_value finds a value of one of them without reading every profile
        @type data_update_url: string
        @param data_update_url: base url for the datafile update service
        @param data_file_update_service: service for the pipeline to use for auto updates instead of the default
        @type data_file_update_service: DataFileUpdateService
        @param data_update_use_url_formatter: This must be set to false to prevent the API from appending the query string parameters that are required when calling the 51Degrees Distributor service.
        @type data_update_use_url_formatter: bool
        """
        if settings is None:
            settings = {}

        arguments = self._map_properties_names(
            {
                "verify_md5": "data_update_verify_md5",
                "data_file_update_base_url": "data_update_url"
            },
            kwargs,
        )

        settings = merge_two_dicts(dict(**arguments), locals())

        settings = merge_two_dicts(settings, settings["settings"])

        del settings["self"]

        super(DeviceDetectionOnPremisePipelineBuilder, self).__init__(settings)

        # Add specific engines


        del settings["settings"]
        device = DeviceDetectionOnPremise(**settings)

        self.add(device)

        # Usage sharing, when on, runs after every other element, so build()
        # moves it after any element the caller adds later.
        self._usage_sharing = ShareUsage() if usage_sharing else None
        if self._usage_sharing is not None:
            self.add(self._usage_sharing)

    def build(self):

        """!
        Build the Pipeline, with usage sharing after every other element.

        @rtype: Pipeline
        @return: Returns a Pipeline
        """

        if self._usage_sharing in self.flow_elements:
            self.flow_elements.remove(self._usage_sharing)
            self.flow_elements.append(self._usage_sharing)
        return super(DeviceDetectionOnPremisePipelineBuilder, self).build()

    def _map_properties_names(self, mappings, arguments):
        if arguments is None:
            return arguments

        return dict(
            map(
                lambda key: (mappings[key], arguments[key]) if key in mappings else (key, arguments[key]),
                arguments
            )
        )