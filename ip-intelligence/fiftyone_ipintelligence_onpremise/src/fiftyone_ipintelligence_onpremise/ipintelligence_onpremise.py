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
import datetime
import multiprocessing
import os.path

from .constants import *

from fiftyone_pipeline_engines.engine import Engine

from fiftyone_pipeline_core.basiclist_evidence_keyfilter import BasicListEvidenceKeyFilter
from fiftyone_pipeline_core.elementdata_pool import ElementDataPool

from .IpIntelligenceEngineModule import *

from .client_ip import (
    client_ip_keys, client_ips, readable_client_ips, reported_addresses)
from .swig_data import SwigData
from .ipintelligence_datafile import IpIntelligenceDataFile

# The Distributor, which serves data files only to a licence key.
DISTRIBUTOR_URL = "https://distributor.51degrees.com/api/v2/download"

LICENCE_KEY_REQUIRED_FOR_UPDATES = (
    "Some enabled features ({}) require a licence key but one has not been "
    "supplied. Supply one with licence_keys, or set {} to False to build "
    "without one. The file system watcher needs no licence key. A key can be "
    "obtained from the 51Degrees website: "
    "https://51degrees.com/pricing?utm_source=code&utm_medium=comment&utm_campaign=51degrees-python&utm_content=fiftyone_ipintelligence_onpremise-src-fiftyone_ipintelligence_onpremise-ipintelligence_onpremise.py&utm_term=licence-key-required-for-updates")


class IpIntelligenceOnPremise(Engine):
    """!
    The IP Intelligence On Premise engine uses a datafile to
    generate a list of properties about an IP address based on
    evidence supplied to it
    """

    def __init__(
        self,
        data_file_path=None,
        data=None,
        auto_update=None,
        cache=None,
        restricted_properties=None,
        licence_keys=None,
        download=True,
        file_system_watcher=False,
        polling_interval=30,
        update_time_maximum_randomisation=600,
        create_temp_data_copy=True,
        performance_profile="Balanced",
        reuse_temp_file=False,
        concurrency=multiprocessing.cpu_count(),
        update_on_start=False,
        data_update_url=DISTRIBUTOR_URL,
        data_update_use_url_formatter=True,
        data_update_verify_md5=True,
        data_update_product_type=None,
        temp_directory=None,
        verify_if_modified_since=True,
        **kwargs
    ):
        """!

        Constructor for the IP Intelligence On Premise Engine.

        @type data_file_path: string
        @param data_file_path: path to the data file (.ipi)
        @type data: binary
        @param data: the content of a data file, to use in place of
        data_file_path. The engine works from memory. A download is given to
        it in memory as well, and there is no file to watch, so download and
        file_system_watcher have no effect. Not used when data_file_path is
        given
        @type auto_update: bool
        @param auto_update: whether to automatically update the datafile when required
        @type restricted_properties: list
        @param restricted_properties: Property names to limit the engine to,
        as a list or as one comma-separated string
        @type licence_keys: string
        @param licence_keys: licence keys to use for the data file update service.
        Needed only when auto_update or update_on_start is on with the default
        data_update_url, and the engine refuses to build without one then. The
        file system watcher needs no key.
        @type download: bool
        @param download: whether to download the datafile or keep it in memory when it is returned from the datafile update service
        @type performance_profile: string
        @param performance_profile: options are: LowMemory, MaxPerformance,
        Balanced, BalancedTemp, HighPerformance. Balanced by default, as in
        the native code.
        @type reuse_temp_file: bool
        @param reuse_temp_file: Indicates that an existing temp file may be used. This should be selected if multiple instances wish to use the same file to prevent high disk usage.
        @type concurrency: int
        @param concurrency: defaults to the number of cpus in the machine
        @type update_on_start : bool
        @param update_on_start : When this is set to true the datafile is updated / downloaded immediately on initialization. This is useful if no initial datafile is present.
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
        @type data_update_url: string
        @param data_update_url: base url for the datafile update service
        @param data_update_use_url_formatter: This must be set to false to prevent the API from appending the query string parameters that are required when calling the 51Degrees Distributor service.
        @type data_update_use_url_formatter: bool
        @param data_update_product_type: The product to ask the 51Degrees Distributor for, such as IPIV4Enterprise. When one is given, every request for a data file names it. When none is given, no request names a product unless the Distributor asks which of several is wanted, and the product of the data file in use is then named.
        @type data_update_product_type: string
        @type temp_directory: string
        @param temp_directory: folder for the temporary copy of the data file and for a download until it replaces the data file. Left unset, the copy is made in the process's working directory, and the download is in the operating system's default folder
        @type verify_if_modified_since: bool
        @param verify_if_modified_since: whether a request for an update sends the date of the data in use in an If-Modified-Since header, so that data which is no newer isn't downloaded

        """

        super(IpIntelligenceOnPremise, self).__init__()

        if cache is not None:
            raise Exception(CACHE_NOT_SUPPORTED)

        self.datakey = "ip"

        self._element_data_pool = ElementDataPool()

        # The evidence key filter, with the key list it was made from. See
        # get_evidence_key_filter.
        self._evidence_key_filter = None

        # The properties listed before the last refresh, which the data in
        # use may not have. See read_properties.
        self.earlier_properties = {}

        # The names given that are not options, which are logged once the
        # engine has a pipeline to log them with.
        self._unknown_options = sorted(set(kwargs) - PIPELINE_OPTIONS)

        if not data_file_path and not data:
            raise Exception("data_file_path or data is required")

        # Only polling and the update on start-up download from the
        # Distributor, so only they need a licence key. The file system
        # watcher needs none.
        auto_update = bool(auto_update)
        update_on_start = bool(update_on_start)
        if data_update_url == DISTRIBUTOR_URL and not licence_keys:
            need_key = [name for name, on in (
                ("auto_update", auto_update),
                ("update_on_start", update_on_start)) if on]
            if need_key:
                raise Exception(LICENCE_KEY_REQUIRED_FOR_UPDATES.format(
                    ", ".join(need_key), " and ".join(need_key)))

        if data_file_path:
            if os.path.isfile(data_file_path) == False and not update_on_start:
                raise Exception("There is no file at " + data_file_path)

            extention = os.path.splitext(data_file_path)[1]

            if extention != ".ipi":
                raise Exception("Data file name must end in .ipi")

            data = None
        else:
            # There is no file to write a download to, nor one to watch.
            download = False
            file_system_watcher = False

        #   Create SWIG wrapper vector for restricted properties and add

        restricted_properties_vector = VectorStringSwig()

        # A configuration file gives a list of names as one comma-separated
        # string. A list is copied, so the caller's own list is left as it
        # was when the metric properties are added below.
        if isinstance(restricted_properties, str):
            restricted_properties = [
                name.strip() for name in restricted_properties.split(",")
                if name.strip()]
        elif restricted_properties:
            restricted_properties = list(restricted_properties)

        if restricted_properties:
            for restricted_property in restricted_properties:
                restricted_properties_vector.append(restricted_property)
            # Add the metric properties to the restricted properties as they
            # are always available
            for metric_property_name in self.get_metric_properties():
                restricted_properties.append(metric_property_name)
            self.set_restricted_properties(restricted_properties)

        properties_list = RequiredPropertiesConfigSwig(restricted_properties_vector)

        # The property names the engine is built with. A property's index is
        # its place in this list, which is fixed at build. An empty list
        # means the engine takes its names from the native code once built.
        self.build_property_names = list(restricted_properties_vector)

        #  Assemble configuration

        config = ConfigIpiSwig()

        available_performance = ["LowMemory", "MaxPerformance", "Balanced", "BalancedTemp", "HighPerformance"]

        if performance_profile not in available_performance:
            raise Exception("Not a valid performance profile")

        if performance_profile == "LowMemory":
            config.setLowMemory()
        if performance_profile == "MaxPerformance":
            config.setMaxPerformance()
        if performance_profile == "Balanced":
            config.setBalanced()
        if performance_profile == "BalancedTemp":
            config.setBalancedTemp()
        if performance_profile == "HighPerformance":
            config.setHighPerformance()

        # Don't set an http_ prefix on evidence keys

        config.setUseUpperPrefixHeaders(False)

        # If auto update is enabled then we must use a temporary copy of the file

        if auto_update == True:
            config.setUseTempFile(True)

        if create_temp_data_copy == True:
            config.setUseTempFile(True)

        config.setReuseTempFile(reuse_temp_file)

        # Left unset, the native code makes its copy in the working directory.

        if temp_directory:
            if not os.path.isdir(temp_directory):
                raise Exception("There is no folder at " + str(temp_directory))
            temp_directories = VectorStringSwig()
            temp_directories.append(str(temp_directory))
            config.setTempDirectories(temp_directories)

        config.setConcurrency(concurrency)

        # Make engine

        self.config = config
        self.properties_list = properties_list
        self.data_file_path = data_file_path

        # The data file is kept whatever the update settings are, because
        # an application that asks for every update itself hands this data
        # file to the data update service with no automatic update on.
        update_url_params = {
            "base_url": data_update_url
        }

        if data_update_product_type:
            update_url_params["product"] = data_update_product_type

        if data_update_use_url_formatter:
            update_url_params = {
                "base_url": data_update_url,
                "type": "IPIV41",
                "product": data_update_product_type if data_update_product_type else None,
                "license_keys": licence_keys if licence_keys else None
            }

            # Remove keys with None values
            update_url_params = {k: v for k, v in update_url_params.items() if v is not None}

        data_file = IpIntelligenceDataFile(flow_element=self, identifier="IPIV41", verify_md5=data_update_verify_md5, auto_update = auto_update, update_on_start = update_on_start, decompress= True, verify_if_modified_since = verify_if_modified_since, path = data_file_path, data = data, download=download, file_system_watcher=file_system_watcher, polling_interval=polling_interval, update_time_maximum_randomisation=update_time_maximum_randomisation, update_url_params = update_url_params, data_update_use_url_formatter = data_update_use_url_formatter)

        if temp_directory:
            data_file.temp_directory = temp_directory

        self.register_data_file(data_file)

    def init_engine(self):

        """!

        Function for initialising the engine, wrapped like this so that an engine can be initialised once the datafile is retrieved if update_on_start is set to true. If this is the case, processing is held until the data file is downloaded and available.

        """

        if(self.data_file_path):
            data = self.data_file_path
        else:
            data = self.data_file.data

        engine = EngineIpiSwig(data, self.config, self.properties_list)

        self.engine = engine

        # The table from each build-time name to its index, made once here
        # so every read goes by index.
        self.property_indexes = self.read_property_indexes()

        self.read_evidence_keys()

        self.read_properties()

    def read_properties(self):

        """!
        Reads the properties the data in use has. They come from the data
        file, so they are read at start-up and again after every refresh.
        """

        properties_internal = self.engine.getMetaData().getProperties()

        properties = {}

        for x in range(properties_internal.getSize()):
            current_property = properties_internal.getByIndex(x)
            if current_property.getAvailable():
                properties[current_property.getName().lower()] = {
                "name": current_property.getName(),
                "type": current_property.getType(),
                "datafiles": list(current_property.getDataFilesWherePresent()),
                "category": current_property.getCategory(),
                "description": current_property.getDescription(),
                "component": self.get_component(current_property),
                "available": current_property.getAvailable()
            }

        # Special properties
        for metric_property_name, metric_property in self.get_metric_properties().items():
            properties[metric_property_name] = metric_property

        # A property that the data no longer has can still be read, and gives
        # the native reason that it has no value. Each dict is set once it is
        # whole, as another thread can read it meanwhile.
        self.earlier_properties = {
            **self.earlier_properties, **self.properties}
        self.properties = properties

    def get_date_published_from_file(self, path):

        """!
        Reads the date a data file was published from its header, without
        loading the file. The data file update service loads a watched or
        downloaded file only when this date is later than that of the data
        in use.
        @type path: string
        @param path: path to the data file
        @rtype: date
        @return: the date the data file was published
        @raise RuntimeError: when the file cannot be opened, is shorter than
        its header, holds no valid date, or is not a data file this engine
        reads
        """

        published = EngineIpiSwig.getPublishedTimeFromFile(path)
        return datetime.date(
            published.getYear(), published.getMonth(), published.getDay())

    def read_evidence_keys(self):

        """!
        Reads the Evidence keys the data in use accepts. The keys come from
        the data file, so they are read at start-up and again after every
        refresh.
        """

        evidence_keys = self.engine.getKeys()
        keys = [evidence_keys.__getitem__(x)
                for x in range(evidence_keys.size())]

        # The client IP keys in the order the native code reads them, with
        # the engine's own spelling, which the native code matches.
        self.client_ip_keys = client_ip_keys(keys)

        self.evidence_keys_list = [key.lower() for key in keys]

    def read_property_indexes(self):

        """!
        The index of each property the engine was built with, keyed by its
        name in lower case. The native code gives a property the place of
        its name among the names the engine was built with, the first place
        where a name is given twice. An engine built with no names takes
        the names the native code gives after the first load, which are
        every property in that data set sorted by name and which a reload
        does not change.
        """

        names = self.build_property_names
        if not names:
            names = list(self.engine.getRequiredProperties())
        indexes = {}
        for index, name in enumerate(names):
            indexes.setdefault(name.lower(), index)
        return indexes

    def get_metric_properties(self):

        """!
        The synthetic properties added by this engine. The IP address
        supplied as evidence is echoed back in the results (dotnet parity).
        """

        return { "ip": {
          "name": 'Ip',
          "type": 'string',
          "category": 'IP Metrics',
          "description": IP_DESCRIPTION,
          "component": "IP Metrics",
          "available": True
        },
        "ipv6": {
          "name": 'IpV6',
          "type": 'string',
          "category": 'IP Metrics',
          "description": IPV6_DESCRIPTION,
          "component": "IP Metrics",
          "available": True
        }}

    def get_evidence_key_filter(self):
        """!
        Returns evidence key filter for the on premise engine.
        Generated via a list of evidence keys from the swig engine

        The filter is kept, as it is asked for once for each Evidence key
        of every request. It is made again only when evidence_keys_list is
        another list, which read_evidence_keys sets after a refresh.

        """

        keys = self.evidence_keys_list
        kept = self._evidence_key_filter
        if kept is None or kept[0] is not keys:
            kept = (keys, BasicListEvidenceKeyFilter(keys))
            self._evidence_key_filter = kept
        return kept[1]


    def set_cache(self, cache):

        """!
        Not supported. Results read from native memory, which is not
        safe to share between requests through a cache.
        """

        raise Exception(CACHE_NOT_SUPPORTED)

    def on_registration(self, pipeline):

        """!

        Function called after the engine is registered with a pipeline
        the engine base class registers the datafile but we also need
        to initialise the SWIG wrapper so call self.init_engine() here
        after the datafile is registered.

        """

        for name in self._unknown_options:
            pipeline.log("warning", UNKNOWN_OPTION.format(name))

        super(IpIntelligenceOnPremise, self).on_registration(pipeline)
        # The native engine is built once, so an engine in several
        # pipelines loads its data file once and every pipeline uses it.
        if getattr(self, "engine", None) is None:
            self.init_engine()

    def close(self):

        """!

        Stop the data file updates and release the native engine. Its data
        is freed once no results read from it are still held, so close
        every FlowData the engine processed as well. Closing the pipeline
        closes the engine.

        """

        super(IpIntelligenceOnPremise, self).close()
        self.engine = None

    def get_client_ips(self, flow_data):

        """!

        The address the engine reports in Ip or IpV6 for the flow data's
        evidence, which is the one the native code looks up.

        @rtype: tuple
        @returns: (ipv4 or None, ipv6 or None), with at most one set

        """

        return client_ips(flow_data.evidence.get_all(), self.client_ip_keys)

    def process_internal(self, flow_data):

        """!

        Internal process method of the IP Intelligence On Premise engine
        Gets properties through the SWIG wrapper and stores them in a
        SwigData extension of the ElementData class. Each property value
        (or lack of) is returned in an AspectPropertyValue wrapper from
        the core Pipeline library. Weighted properties are returned as
        lists of {"value": ..., "weighting": ...} dictionaries.

        """

        if getattr(self, "engine", None) is None:
            raise Exception(ENGINE_CLOSED)

        # Only the client IP values that are read reach the native code,
        # each as its address alone, so the first of them is the address
        # the native code looks up and the one reported in Ip or IpV6.
        found = readable_client_ips(
            flow_data.evidence.get_all(), self.client_ip_keys)

        evidence = EvidenceIpiSwig()

        for key, address in found:
            evidence.__setitem__(key, str(address))

        result = self.engine.process(evidence)

        ipv4, ipv6 = reported_addresses(found)

        data = self._element_data_pool.take()
        if data is None:
            data = SwigData(self, result, echo_ip=ipv4, echo_ipv6=ipv6)
        else:
            data.swig_results = result
            data.echo_ip = ipv4
            data.echo_ipv6 = ipv6

        flow_data.set_element_data(data)

    def get_component(self, property_metadata):
        return self.engine.getMetaData().getComponentForProperty(property_metadata).getName()
