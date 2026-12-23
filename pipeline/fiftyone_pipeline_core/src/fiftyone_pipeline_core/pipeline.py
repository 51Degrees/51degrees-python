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

import threading
from types import MappingProxyType

from .evidence_keyfilter import EvidenceKeyFilter
from .flowdata import FlowData
from .flowelement import cache_reuses_data
from .logger import Logger
from .messages import Messages


def is_usage_sharing_element(flow_element):

    """!
    Whether a FlowElement is the usage sharing element. That element sets
    the class attribute is_usage_sharing_element to True, because this
    package cannot import it.

    @type flow_element: FlowElement
    @param flow_element: The FlowElement to check
    @rtype: bool
    @return: True for the usage sharing element
    """

    return getattr(flow_element, "is_usage_sharing_element", False) is True


def check_usage_sharing_last(flow_elements):

    """!
    Refuse FlowElements that put the usage sharing element anywhere but
    last. It shares the Evidence the other FlowElements add, so it runs after
    all of them. A Pipeline here has no parallel groups, so the element is
    always outside one.

    @type flow_elements: sequence of FlowElement
    @param flow_elements: The FlowElements, in the order they run
    @raise ValueError: if a usage sharing element is not the last one
    """

    count = len(flow_elements)
    for index, flow_element in enumerate(flow_elements):
        if index < count - 1 and is_usage_sharing_element(flow_element):
            raise ValueError(Messages.USAGE_SHARING_NOT_LAST.format(
                type(flow_element).__name__, index + 1, count))


# Held while a Pipeline checks its elements and adds itself to their lists
# of pipelines, and while a cache is checked and given to an element, so
# that each of the two is one step to the other.
shared_data_lock = threading.RLock()


def keys_written_by(flow_element):

    """!
    The data keys, in lower case, of the ElementData a FlowElement may write
    while it processes, being its own and those it names in its
    shared_data_keys.

    @type flow_element: FlowElement
    @param flow_element: The FlowElement
    @rtype: tuple
    @return: The keys, in lower case
    """

    # An empty data key is no data, so it is left out.
    keys = [str(getattr(flow_element, "datakey", "")).lower()]
    shared = getattr(flow_element, "shared_data_keys", ()) or ()
    if isinstance(shared, str):
        shared = (shared,)
    for key in shared:
        key = str(key).lower()
        if key not in keys:
            keys.append(key)
    return tuple(key for key in keys if key)


def data_keys_held_by(flow_element):

    """!
    The data keys, in lower case, that a FlowElement's ElementData is held
    under, as its element_data_keys give them.

    @type flow_element: FlowElement
    @param flow_element: The FlowElement
    @rtype: tuple
    @return: The keys, in lower case
    """

    held = getattr(flow_element, "element_data_keys", None)
    keys = held() if held is not None else (
        getattr(flow_element, "datakey", ""),)
    return tuple(str(key).lower() for key in keys if key)


def _writer_of(flow_element, flow_elements, written, held):

    # Another of the FlowElements that may write a key the ElementData of
    # flow_element is held under, by sharing it or by having it as its own
    # data key, or None.
    keys = set(held(flow_element))
    for writer in flow_elements:
        if writer is not flow_element and keys.intersection(written(writer)):
            return writer
    return None


def _refuse(message, flow_element, writer):
    raise ValueError(message.format(
        type(flow_element).__name__, getattr(flow_element, "datakey", ""),
        type(writer).__name__, getattr(writer, "datakey", "")))


def check_shared_data_writer(flow_element, flow_elements,
                             written=keys_written_by,
                             held=data_keys_held_by):

    """!
    Refuse FlowElements where another one may write the ElementData of
    flow_element, by naming a key it is held under in shared_data_keys or
    by having that key as its own data key. The caller checks this only
    where flow_element can give one instance of its data to more than one
    request, as an engine with a results cache does, because the writer
    would then write into an instance other requests read. A Pipeline here
    has no parallel groups, so every element is at the top level.

    @type flow_element: FlowElement
    @param flow_element: The FlowElement whose data must not be written
    @type flow_elements: sequence of FlowElement
    @param flow_elements: The FlowElements of a Pipeline
    @type written: function
    @param written: Gives the keys, in lower case, a FlowElement may write,
    being those a built Pipeline holds for it
    @type held: function
    @param held: Gives the keys, in lower case, a FlowElement's data is held
    under, being those a built Pipeline holds for it
    @raise ValueError: if another FlowElement may write the data
    """

    writer = _writer_of(flow_element, flow_elements, written, held)
    if writer is not None:
        _refuse(Messages.SHARED_DATA_REUSED, flow_element, writer)


def check_shared_data_not_reused(flow_elements, written=keys_written_by,
                                 held=data_keys_held_by):

    """!
    Refuse FlowElements where one may write the ElementData of another that
    gives one instance of its data to more than one request, as
    check_shared_data_writer says. An element that does not subclass
    FlowElement is asked through its cache attribute, as FlowElement does.
    An element whose data another may write, and which takes a cache
    through set_cache without saying it refuses one given once the Pipeline
    is built, as an engine from an earlier release does, is refused too,
    because nothing would refuse that cache.

    @type flow_elements: sequence of FlowElement
    @param flow_elements: The FlowElements of a Pipeline
    @type written: function
    @param written: Gives the keys, in lower case, a FlowElement may write
    @type held: function
    @param held: Gives the keys, in lower case, its data is held under
    @raise ValueError: if one may write the data of another that reuses it,
    or that cannot refuse a later cache
    """

    for flow_element in flow_elements:
        writer = _writer_of(flow_element, flow_elements, written, held)
        if writer is None:
            continue
        reuses = getattr(flow_element, "reuses_element_data", None)
        if reuses is not None:
            reused = reuses()
        else:
            reused = cache_reuses_data(getattr(flow_element, "cache", None))
        if reused:
            _refuse(Messages.SHARED_DATA_REUSED, flow_element, writer)
        if callable(getattr(flow_element, "set_cache", None)) and \
                not getattr(flow_element, "refuses_later_cache", False):
            _refuse(Messages.SHARED_DATA_CACHE_NOT_REFUSED, flow_element,
                    writer)


class PipelineEvidenceKeyFilter(EvidenceKeyFilter):

    """!
    The Evidence a Pipeline accepts, being every key one of its FlowElements
    accepts. Each element is asked when a key is checked, in the order the
    elements run, and nothing an element answers is kept, as an element's
    list can change once its data or the cloud service's answer arrives.
    Making the filter asks no element, so a Pipeline is built while an
    element cannot yet say what it accepts.

    This is the filter that decides which evidence processing keeps, and
    which evidence the web integration counts as used.

    """

    def __init__(self, pipeline):
        self.pipeline = pipeline

    def filter_evidence_key(self, key):
        return any(
            element.filter_evidence_key(key)
            for element in self.pipeline.flow_elements)


class Pipeline:

    """!
    Pipeline holding a list of FlowElements for processing,
    can create FlowData that will be passed through these,
    collecting ElementData
    Should be constructed through the PipelineBuilder class

    A Pipeline cannot be changed once it is built. flow_elements and
    flow_elements_display_list are tuples, and flow_elements_list, the
    elements by data key, is a read-only mapping. Each is a property with
    no setter. Code can read them, and adding, removing or replacing an
    element, or binding one of them again, raises an error.

    """

    def __init__(self, flow_elements, logger=Logger(), suppress_process_exceptions = False, data_file_update_service = None, auto_close_elements = True):

        """!
        Pipeline constructor.

        @type flow_elements: list[FlowElement]
        @param flow_elements: The flowElements, in the order they run. The
        pipeline keeps a copy, so changing this list afterwards changes
        nothing. A usage sharing element must be the last one.

        @type logger: Logger
        @param logger: A logger to attach to the pipeline

        @type suppress_process_exceptions: boolean
        @param suppress_process_exceptions: If true then pipeline will suppress 
        exceptions added to FlowData.errors otherwise will throw the exception
        occurred during the processing of first element.

        @type auto_close_elements: boolean
        @param auto_close_elements: If true, the default, closing the
        pipeline closes its flow elements. Set it to false when the elements
        are shared with another pipeline, and close each element once every
        pipeline using it is finished with.

        @rtype: Pipeline
        @return: Returns a Pipeline
        @raise ValueError: if a usage sharing element is not the last
        flowElement, before any element is registered, or if a flowElement
        may write the data of one that gives an instance of its data to
        more than one request, checked before the elements are registered
        and again once they all are

        """

        self._flow_elements = tuple(flow_elements)

        check_usage_sharing_last(self._flow_elements)

        self.logger = logger

        self.suppress_process_exceptions = suppress_process_exceptions

        self.auto_close_elements = auto_close_elements

        # The checks, and each addition of the Pipeline to an element's list
        # of pipelines, hold the lock, so a cache given on another thread is
        # checked either before an element knows of the Pipeline or after.
        # Registering an element, which can load data, does not hold it.
        with shared_data_lock:
            check_shared_data_not_reused(self._flow_elements)

        # Built once here, as it is always needed and the Pipeline's
        # elements do not change. It is made before the elements are
        # registered, so one that filters evidence as it is registered
        # finds it. It asks each element when a key is checked, so an
        # element whose keys arrive later is still read.
        self._evidence_key_filter = PipelineEvidenceKeyFilter(self)

        # Filled below as each element is registered, so an element finds
        # those registered before it, and read only through this view.
        elements_by_key = {}
        self._flow_elements_list = MappingProxyType(elements_by_key)

        self._flow_elements_display_list = ()

        # The keys each element may write and holds its data under, held
        # once the elements are registered, so a change to an element's
        # data key or shared_data_keys after the Pipeline is built changes
        # neither where its data is kept, what it may write, nor the checks.
        self._keys = None

        # The pipeline the caller's update service had, put back if this
        # Pipeline is not made.
        previous = None
        if data_file_update_service != None:
            previous = getattr(data_file_update_service, "pipeline", None)
            self.data_file_update_service = data_file_update_service
            self.data_file_update_service.register_pipeline(self)

        # The data files not yet registered for checks and updates, so a
        # Pipeline that is not made stops the checks registering started.
        data_files = [
            data_file for data_file in (
                getattr(flow_element, "data_file", None)
                for flow_element in self._flow_elements)
            if data_file is not None
            and not getattr(data_file, "registered", False)]

        try:
            for flow_element in self._flow_elements:

                # Notify element that it has been registered in the pipeline
                flow_element.on_registration(self)

                elements_by_key[flow_element.datakey] = flow_element

                with shared_data_lock:
                    flow_element.pipelines.append(self)

                if not flow_element.exclude_from_messages:
                    self._flow_elements_display_list += (
                        flow_element.datakey,)

            with shared_data_lock:
                self._hold_keys()

                # The elements this Pipeline made hold a cache, which let it
                # go again, before the lock is let go, if the Pipeline is
                # not made.
                held_caches = []
                try:
                    # Each element that reads a cache holds the one it now
                    # has, so a cache given later reaches it only through
                    # its own check. The check below then reads the caches
                    # held.
                    for flow_element in self._flow_elements:
                        hold_cache = getattr(
                            flow_element, "hold_cache", None)
                        if hold_cache is not None and hold_cache():
                            held_caches.append(flow_element)

                    # An element may be given a cache while it is
                    # registered, which neither the check above nor the
                    # cache's own check sees.
                    check_shared_data_not_reused(
                        self._flow_elements, self.keys_written_by,
                        self.data_keys_held_by)
                except BaseException:
                    for flow_element in held_caches:
                        release_cache = getattr(
                            flow_element, "release_cache", None)
                        if release_cache is not None:
                            release_cache()
                    raise
        except BaseException:
            with shared_data_lock:
                self._undo_registration(data_files, data_file_update_service,
                                        previous)
            raise

    def _hold_keys(self):

        # Holds each element's data key, the keys it may write and the keys
        # its data is held under. A key an element shares is kept only
        # where an element of the Pipeline holds its data under it, so data
        # put under a key no element names is never opened to another.
        held = {
            id(flow_element): data_keys_held_by(flow_element)
            for flow_element in self._flow_elements}
        named = set()
        for keys in held.values():
            named.update(keys)
        self._keys = {}
        for flow_element in self._flow_elements:
            own = str(flow_element.datakey).lower()
            written = tuple(
                key for key in keys_written_by(flow_element)
                if key == own or key in named)
            self._keys[id(flow_element)] = (
                own, written, held[id(flow_element)])

    def _held(self, flow_element, index, live):

        # One of the keys held for an element of this Pipeline, or the live
        # value for an element not held.
        held = self._keys.get(id(flow_element)) if self._keys else None
        return live(flow_element) if held is None else held[index]

    def data_key_of(self, flow_element):

        """!
        The data key, in lower case, that the ElementData of a FlowElement
        of this Pipeline is kept under, as it was when the Pipeline was
        built.

        @type flow_element: FlowElement
        @param flow_element: A FlowElement of this Pipeline
        @rtype: str
        @return: The data key, in lower case
        """

        return self._held(flow_element, 0,
                          lambda element: str(element.datakey).lower())

    def keys_written_by(self, flow_element):

        """!
        The data keys, in lower case, of the ElementData a FlowElement of
        this Pipeline may write while it processes, being its own and those
        it shares, as they were when the Pipeline was built.

        @type flow_element: FlowElement
        @param flow_element: A FlowElement of this Pipeline
        @rtype: tuple
        @return: The keys, in lower case
        """

        return self._held(flow_element, 1, keys_written_by)

    def data_keys_held_by(self, flow_element):

        """!
        The data keys, in lower case, that the ElementData of a FlowElement
        of this Pipeline is held under, as they were when the Pipeline was
        built.

        @type flow_element: FlowElement
        @param flow_element: A FlowElement of this Pipeline
        @rtype: tuple
        @return: The keys, in lower case
        """

        return self._held(flow_element, 2, data_keys_held_by)

    def _undo_registration(self, data_files, service, previous):

        # Takes the Pipeline off each element's list of pipelines, stops the
        # checks of each data file in data_files registered since, and gives
        # the caller's update service back the pipeline it had, when the
        # Pipeline is refused or an element fails to register.
        for flow_element in self._flow_elements:
            pipelines = getattr(flow_element, "pipelines", None)
            if pipelines is not None and self in pipelines:
                pipelines.remove(self)
        used = getattr(self, "data_file_update_service", None)
        if used is not None:
            for data_file in data_files:
                if getattr(data_file, "registered", False):
                    used.unregister_data_file(data_file)
        if service is not None and \
                getattr(service, "pipeline", None) is self:
            service.pipeline = previous

    @property
    def flow_elements(self):
        """!
        The FlowElements, in the order they run, as a tuple.
        """
        return self._flow_elements

    @property
    def flow_elements_list(self):
        """!
        The FlowElements by data key, as a read-only mapping.
        """
        return self._flow_elements_list

    @property
    def flow_elements_display_list(self):
        """!
        The data keys named in messages, as a tuple.
        """
        return self._flow_elements_display_list

    def create_flowdata(self):

        """!
        Create a FlowData based on what's in the pipeline
        
        @rtype: FlowData
        @return: Return a FlowData

        """

        return FlowData(self)

    def close(self):

        """!
        Close the flow elements, which releases the native data they hold
        and stops the updates of their data files, unless the pipeline was
        built with auto_close_elements set to false. Use a with statement
        so that this happens when the pipeline is finished with.

        FlowData created by the pipeline are not closed by it. Close each
        one as well, because the results it holds keep the engine's data in
        memory until they are released.

        @raise Exception: the first error a flow element raised when it was
        closed, once every element has been closed

        """

        if not self.auto_close_elements:
            return

        # Every element is closed even if one fails, and the first failure
        # is raised once they all have been.
        failure = None
        for flow_element in self.flow_elements:
            close = getattr(flow_element, "close", None)
            if close is None:
                continue
            try:
                close()
            except Exception as e:
                if failure is None:
                    failure = e
        if failure is not None:
            raise failure

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, exc_traceback):
        self.close()

    def log(self, level, message):

        """!
        Log a message using the Logger.log of the pipeline's Logger.

        @type level: string
        @param level: level of log message

        @type message: string
        @param message: Returns content of log message

        """

        self.logger.log(level, message)

    def get_element(self, key):

        """!
        Get a flowElement by its name.

        @type key: string
        @param key: name of flowElement

        @rtype: FlowElement
        @return: Returns the FlowElement indicated

        """

        return self.flow_elements_list[key]

    def get_evidence_key_filter(self):

        """!
        The Evidence the Pipeline accepts, being every key one of its
        FlowElements accepts. The filter is built when the Pipeline is
        created, and the same one is returned every time.

        @rtype: EvidenceKeyFilter
        @return: Returns an EvidenceKeyFilter

        """

        return self._evidence_key_filter

    def element_not_found(self, element, flowdata):
        """!
        Trigger error when an element cannot be found in the pipeline

        @type element: string
        @param element: name of flowelement 
        @type flowdata: flowdata
        @param element: flowdata being processsed 
        @raise Exception: always, naming the keys the FlowData does hold

        """

        # A list, so the keys are shown in square brackets.
        raise Exception(
            "There is no element data for " + element + " against this "
            "flow data. Available element data keys are: " +
            str(list(flowdata.pipeline.flow_elements_display_list)))


    def get_properties(self):

        """!
        Get all properties of all flowElements in the pipeline.

        @rtype: dict of {string : DataPropertyDictionary}
        @return: Returns dictionary of all properties in a pipeline keyed by each flowElement's FlowElement.datakey.

        """

        output = {}

        for flow_element in self.flow_elements:
            properties = flow_element.get_properties()

            output[flow_element.datakey] = properties

        return output
