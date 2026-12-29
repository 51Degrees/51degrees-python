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

from .elementdata import ElementData, _FlowDataDict, _own_attribute
from .evidence import Evidence
from .flowerror import FlowError
from .messages import Messages
import traceback
import sys
from collections.abc import MutableMapping


def _find(node, key):

    # Follows the links from the node given to the first, so newest, node
    # for the key.
    while node is not None:
        if node.key == key:
            return node
        node = node.next
    return None


class _ElementDataNode(object):

    """!
    One Element Data in a FlowData's list. A node never changes once it is
    in the list, so a reader follows the links with no lock.
    """

    __slots__ = ("key", "element_data", "next")

    def __init__(self, key, element_data, next):
        self.key = key
        self.element_data = element_data
        self.next = next


class ElementDataView(MutableMapping):

    """!
    The Element Data of a FlowData, keyed by data key, as the list was when
    the view was taken. Adds made elsewhere after that are not seen, so a
    reader part way through always sees a whole list.

    Setting a key adds to the FlowData, and this view then shows the list
    as it is after the add. Element Data is not removed, so del, pop,
    popitem and clear raise TypeError. copy gives a dict.

    Once the FlowData has finished processing the view is read only, so
    setting a key, update, setdefault and |= raise as a write to the
    FlowData does.

    Iteration gives each key once, in the order the keys were first added.
    While a Pipeline processes, each Flow Element adds its own in turn, so
    that is Pipeline order. Element Data added another way, such as before
    processing, is listed by when it was added.
    """

    def __init__(self, flowdata, head):
        self._flowdata = flowdata
        self._head = head

    def _latest(self):
        # The list holds the newest first, so it is sorted into the order
        # the keys were added, keeping the newest Element Data for each.
        nodes = []
        node = self._head
        while node is not None:
            nodes.append(node)
            node = node.next
        latest = {}
        for node in reversed(nodes):
            latest[node.key] = node.element_data
        return latest

    def __getitem__(self, key):
        node = _find(self._head, key)
        if node is None:
            raise KeyError(key)
        return node.element_data

    def _finished(self):
        # Read from the FlowData's own fields, because FlowData treats an
        # attribute it does not have as the key of Element Data.
        return _own_attribute(self._flowdata, "processed")

    def __setitem__(self, key, element_data):
        if self._finished():
            raise Exception(
                Messages.FLOW_DATA_FINISHED.format(_GIVEN["data"]))
        self._flowdata._add(key, element_data)
        # This view now shows the list with the add, as a mapping should.
        self._head = self._flowdata._head

    def __delitem__(self, key):
        message = "Element Data is not removed from a FlowData"
        if self._finished():
            message += (". This FlowData has finished processing, so it "
                        "is read only")
        raise TypeError(message)

    def __ior__(self, other):
        self.update(other)
        return self

    def __iter__(self):
        return iter(self._latest())

    def __len__(self):
        return len(self._latest())

    def __repr__(self):
        return repr(self._latest())

    def copy(self):
        return self._latest()

    def keys(self):
        return self._latest().keys()

    def values(self):
        return self._latest().values()

    def items(self):
        return self._latest().items()



def _set_finished(element_data, finished):

    # Records whether the FlowElement that writes the data has finished, which
    # ElementData checks before a write. Data of another type is left alone.
    if isinstance(element_data, ElementData):
        object.__setattr__(element_data, "_finished", finished)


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


# What FlowData._writing holds while processing between FlowElements, when
# no ElementData may be written.
_NO_ELEMENT = object()


# The attributes that hold what a FlowData has been given, each with what
# it holds for the message when a finished FlowData is written.
_GIVEN = {"data": "ElementData", "errors": "an error", "evidence": "Evidence"}


def _give_back(element_data):

    # Gives the data back to the pool of the FlowElement that made it, if
    # that element keeps one. An element that is not a FlowElement has no
    # get_element_data_pool and keeps no pool.
    if isinstance(element_data, ElementData):
        flow_element = _own_attribute(element_data, "flow_element")
        get_pool = getattr(flow_element, "get_element_data_pool", None)
        pool = get_pool() if callable(get_pool) else None
        if pool is not None:
            pool.give_back(element_data)


class FlowData:
    """!
    FlowData is created by a specific Pipeline
    It collects evidence set by the user
    It passes evidence to FlowElements in the Pipeline
    These elements can return ElementData or populate an errors object

    The Element Data is kept in a linked list, newest first. An add puts a
    new node at the head with a plain write and takes no lock, because no
    parallel group adds at the same time. Readers follow the links with no
    lock.

    A FlowData is not safe to use from several threads at once. It is used
    by one thread at a time, and where one is shared across threads, the
    caller is responsible for any locking, for example by wrapping each use
    in a lock of its own. A web application creates a FlowData for each
    request, uses it only in the code that handles that request, and closes
    it when the request ends.

    Once processing has finished, a FlowData is read only. Adding Evidence,
    ElementData or errors to it raises, whether through its methods or
    through the dicts data, errors and evidence.get_all() return. Only
    process() sets processed, and setting it back is not supported.

    A FlowElement writes its own ElementData while it processes, and sets
    values in ElementData it shares, as its shared_data_keys say, with
    set_value.

    """

    # The FlowElement now processing, _NO_ELEMENT between FlowElements, or
    # None before processing, when the caller may set values. Class
    # defaults, so a missing attribute is not read as a data key.
    _writing = None
    # The data keys _writing may write, and the head of the list when it
    # started, so the ElementData it added itself can be found.
    _writing_keys = ()
    _first_added = None

    def __init__(self, pipeline):

        """!
        FlowData constructor.

        @type pipeline: Pipeline
        @param pipeline: parent pipeline

        """

        # The newest node of the Element Data list. See data.
        self._head = None
        # The one view given once processing has finished. See data.
        self._finished_view = None
        self.errors = {}
        self.pipeline = pipeline
        self.processed = False
        self.stopped = False
        self.evidence = Evidence(self)
        # Set by close(), so that a second call gives nothing back again.
        self._closed = False

    def __setattr__(self, name, value):

        """!
        Set an attribute. The errors are kept in a dict that refuses
        writes once processing has finished, as the views of the
        ElementData do, and neither they nor the Evidence can be replaced
        then.

        @raise Exception: when one of them is set once processing has
        finished
        """

        if name in _GIVEN:
            # Read from the instance's own fields, because a missing
            # attribute is treated as the key of ElementData.
            if _own_attribute(self, "processed"):
                raise Exception(Messages.FLOW_DATA_FINISHED.format(
                    _GIVEN[name]))
            # The ElementData goes to the data property as it was given,
            # which builds the list from it.
            if name == "errors":
                value = _FlowDataDict(self, _GIVEN[name], value)
        object.__setattr__(self, name, value)

    def process(self):

        """!
        Runs the process function on every attached flowElement allowing data to be changed based on evidence.
        This can only be run once per FlowData instance.

        @rtype: FlowData
        @return: Returns flowdata
        @raise Exception: the first error a flow element raised, unless the
        Pipeline suppresses process exceptions, and every error is in errors
        either way. A second call raises the error saying this FlowData has
        already been processed, as a finished FlowData takes no more errors.

        """

        # A finished FlowData takes no more errors, so a second call raises.
        if self.processed:
            raise Exception(Messages.FLOW_DATA_PROCESSED)

        # filter evidence before processing
        try:
            self.evidence.filter()
        except Exception as e:
            flow_error = FlowError("global", e, traceback.format_exc())
            self.set_error(flow_error)

        # A Pipeline holds the keys each element shares as they were when it
        # was built.
        written_by = getattr(
            self.pipeline, "keys_written_by", keys_written_by)
        self._writing = _NO_ELEMENT
        for flow_element in self.pipeline.flow_elements:
            if self.stopped is not True:
                keys = written_by(flow_element)
                # A FlowElement that shares data another added may write it
                # again while it processes.
                for key in keys:
                    _set_finished(self.data.get(key), False)
                self._writing = flow_element
                self._writing_keys = keys
                self._first_added = self._head
                # All errors are caught and stored in an errors array keyed by the
                # flowElement that set the error
                try:
                    flow_element.process(self)
                except Exception:
                    flow_error = FlowError(flow_element.datakey, sys.exc_info()[1], traceback.format_exc())
                    self.set_error(flow_error)
                finally:
                    # The data the element added is finished, whatever key
                    # it is under, and so is the data it shares.
                    node = self._head
                    while node is not None and node is not self._first_added:
                        _set_finished(node.element_data, True)
                        node = node.next
                    self._writing = _NO_ELEMENT
                    self._writing_keys = ()
                    self._first_added = None
                    for key in keys:
                        _set_finished(self.data.get(key), True)

        # Data added before processing, or under another FlowElement's key,
        # is finished too.
        for element_data in list(self.data.values()):
            _set_finished(element_data, True)

        # Set processed flag to true. flowdata can only be processed once,
        # and is read only from now on.
        self.processed = True

        if self.errors and self.pipeline.suppress_process_exceptions is False:
            errored_flow_element_key = next(iter(self.errors))
            flowErrorObj = self.errors[errored_flow_element_key]             
            raise flowErrorObj.exception_instance 

        return self

    def close(self):

        """!
        Release the native resources held by the element data in this
        FlowData, such as the results of an on-premise engine, which keep
        the engine's data in memory until they are released. Use a with
        statement so that this happens as soon as the FlowData is finished
        with, rather than when the garbage collector next runs.

        Only element data with a close method of its own is closed, so
        element data that needs no cleanup, such as an entry in a results
        cache, is left alone. Values already read are unaffected.

        Each element data is then given back to the ElementDataPool of the
        FlowElement that made it, if that element keeps one, for a later
        request to reuse. So keeping a reference to element data after its
        FlowData is closed is not supported, because another request may
        then change its values. Reads are not checked for this. Data a
        cache may hold is never given back. A second call does nothing.

        """

        if self._closed:
            return
        self._closed = True

        given_back = set()
        for element_data in list(self.data.values()):
            # Data held under two keys is closed and given back once.
            if id(element_data) in given_back:
                continue
            given_back.add(id(element_data))
            # Looked up on the class, because ElementData treats an
            # attribute it does not have as the name of a property.
            close = getattr(type(element_data), "close", None)
            if callable(close):
                # Closing is not a write, and ElementData opens itself for
                # its close method.
                close(element_data)
            # Given back only once its close has returned. Data whose close
            # waits for a lazy task still writing it so goes back only after
            # that task has finished, which the specification requires.
            _give_back(element_data)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, exc_traceback):
        self.close()

    def set_value(self, data_key, name, value):

        """!
        Set the property name in the ElementData under data_key to value,
        for a FlowElement that shares that data, as its shared_data_keys
        say, while it processes. A FlowElement may also set values in its
        own data and in data it added itself while processing, and the
        caller may before processing. Keys and names are compared without
        regard to case.

        @type data_key: str
        @param data_key: the data key of the ElementData
        @type name: str
        @param name: the property name
        @type value: mixed
        @param value: the value, which the data's get then gives in place
        of the one it would read
        @rtype: bool
        @return: True once the data holds the value, or False when there is
        no ElementData under data_key, such as in a Pipeline with no element
        that provides it, when nothing is set
        @raise Exception: when the FlowElement now processing neither
        provides nor shares the data, or once processing has finished

        """

        if self.processed:
            raise Exception(Messages.FLOW_DATA_FINISHED.format("a value"))
        key = data_key.lower()
        node = _find(self._head, key)
        if node is None:
            return False
        if not self._may_write(key):
            raise Exception(Messages.ELEMENT_DATA_NOT_SHARED.format(data_key))
        if not isinstance(node.element_data, ElementData):
            return False
        return node.element_data.set_value(name, value)

    def _may_write(self, key):

        # Whether the ElementData under the key, in lower case, may be
        # written now.
        writing = self._writing
        if writing is None:
            return True
        if writing is _NO_ELEMENT:
            return False
        if key in self._writing_keys:
            return True
        node = self._head
        while node is not None and node is not self._first_added:
            if node.key == key:
                return True
            node = node.next
        return False

    def get_from_element(self, flow_element):

        """!
        Retrieve data by FlowElement object.

        @type flow_element: FlowElement
        @param flow_element: FlowElement that created the data of interest

        @rtype: ElementData
        @return: Returns data that was created by the flowElement held in the FlowData

        """

        try:
            return self.get(self.data_key_of(flow_element))

        except Exception:
            return None

    def data_key_of(self, flow_element):

        """!
        The data key, in lower case, a FlowElement's ElementData is kept
        under in this FlowData, being the one it had when its Pipeline was
        built.

        @type flow_element: FlowElement
        @param flow_element: A FlowElement of the Pipeline
        @rtype: str
        @return: The data key, in lower case
        """

        data_key_of = getattr(self.pipeline, "data_key_of", None)
        if data_key_of is not None:
            return data_key_of(flow_element)
        return str(flow_element.datakey).lower()


    def get(self, flow_element_key):

        """!
        Retrieve data by flowElement key.
        Called by FlowData.get_from_element method.

        @type flow_element_key: string
        @param flow_element_key: FlowElement.datakey of the FlowElement that created the data of interest

        @rtype: ElementData
        @return: Returns data in the FlowData instance that is under the specified key
        @raise Exception: where this FlowData holds no data under the
        key, with a message naming the keys it does hold

        """

        try:
            node = _find(self._head, flow_element_key.lower())
        except Exception:
            node = None

        if node is None:
            return self.pipeline.element_not_found(flow_element_key, self)

        return node.element_data

    def __getattr__(self, flow_element_key):

        """!
        Magic getter to allow retrieval of data from FlowData.data[flowElementKey] by flowElement name.
        For example, instead of `flowdata.get("device")` you can use `flowdata.device`

        @type flow_element_key: string
        @param flow_element_key: datakey of the FlowElement that created the data of interest

        @rtype: ElementData
        @raise Exception: where this FlowData holds no data under the
        key, with a message naming the keys it does hold
        
        """

        return self.get(flow_element_key)

    def __getitem__(self, flow_element_key):

        """!
        Magic method in Python, which when used in a class, allows its instances to use the [] (indexer) operators.
        For example, instead of `flowdata.get("device")` you can use `flowdata["device"]`

        @type flow_element_key: string
        @param flow_element_key: datakey of the FlowElement that created the data of interest

        @rtype: ElementData
        @raise Exception: where this FlowData holds no data under the
        key, with a message naming the keys it does hold
        
        """

        return self.get(flow_element_key)
		
    def set_element_data(self, element_data):

        """!
        Set data (used by flowElement) within FlowData.data

        @type element_data: ElementData
        @param element_data: elementData to be added to flowdata
        @raise Exception: once this FlowData has finished processing

        """

        if self.processed:
            raise Exception(Messages.FLOW_DATA_FINISHED.format("ElementData"))

        # Kept under the data key in lower case, which is how get reads it,
        # being the one the element had when its Pipeline was built.
        self._add(self.data_key_of(element_data.flow_element), element_data)

    def _add(self, key, element_data):

        # A new node at the head. A reader that has already read the head
        # keeps the list it saw.
        self._write_head(_ElementDataNode(key, element_data, self._head))

    def _write_head(self, head):

        # The only write of the list, with a plain write, as no parallel
        # group adds at the same time.
        self._head = head

    @property
    def data(self):

        """!
        The Element Data in this FlowData, keyed by data key in lower case,
        as the list is now. Iteration gives Pipeline order.

        Each read gives a view of its own while Element Data can still be
        added. Once processing has finished nothing is added, so every
        read gives the same view.

        @rtype: ElementDataView
        """

        if _own_attribute(self, "processed"):
            view = _own_attribute(self, "_finished_view")
            if view is None:
                view = ElementDataView(self, self._head)
                self._finished_view = view
            return view
        return ElementDataView(self, self._head)

    @data.setter
    def data(self, contents):

        # Replaces the list with the contents given, in their order. The
        # new list is built first and put in place with one write, so a
        # reader sees the old list or the new one. The mapping given is
        # copied, so later changes to it are not seen.
        head = None
        for key, element_data in contents.items():
            head = _ElementDataNode(key, element_data, head)
        self._write_head(head)


    def _error_log_text(self, text, error):

        """!
        The text of an error as it is kept and logged. Each element of the
        Pipeline can change it, whichever element the error is of.

        @type text: string
        @param text: the traceback, the text set_error was given, or part of
        another log entry about the request
        @type error: Exception
        @param error: the error, or None for another log entry
        @rtype: string
        @return: the text to keep and log
        """

        for flow_element in self.pipeline.flow_elements:
            try:
                changed = flow_element.error_log_text(text, self, error)
            except Exception:
                # The text stays as it was before this element.
                continue
            if isinstance(changed, str):
                text = changed
        return text

    def set_error(self, flow_error):
    
        """!
        Set error (should be keyed by flowElement datakey)

        @type error: FlowError
        @param error: Flow Error
        @raise Exception: once this FlowData has finished processing

        """

        if self.processed:
            raise Exception(Messages.FLOW_DATA_FINISHED.format("an error"))

        given = getattr(flow_error, "exception_traceback", None)
        if not isinstance(given, str):
            given = ""
        text = self._error_log_text(
            given, getattr(flow_error, "exception_instance", None))
        if text != given:
            try:
                flow_error.exception_traceback = text
            except Exception:
                # An error of the caller's own that can't be written to is
                # kept as it is. The log entry has the changed text.
                pass
        self.errors[flow_error.flow_element] = flow_error

        log_message = "Error occurred during processing"

        if flow_error.flow_element:
            
            log_message = log_message + " of " + flow_error.flow_element + ". \n" + text

        self.pipeline.log("error", log_message)


    def get_evidence_datakey(self):
        """!
        Get a list of evidence stored in the flowdata, filtered by
        its flowElements' evidenceKeyFilters

        @rtype: list
        @return: Returns filtered evidence
        """
        # TODO: Research and fix this method. It is probably not working as expected.
        #   Temp. fix is introduced at the end of this method.

        # requestedEvidence = list()
        #
        # for flow_element in self.pipeline.flow_elements:
        #     requested_evidence = requestedEvidence.extend(flow_element.filter_evidence(self))
        #
        # return requested_evidence
        return [fe.filter_evidence(self) for fe in self.pipeline.flow_elements]

    def stop(self):

        """!
        Stop processing any subsequent flowElements
        @return void
        
        """

        self.stopped = True

    def get_where(self, metakey, metavalue):

        """!
        Get data from flowElement based on property meta data

        @type metakey: str
        @param metakey: metakey shared by all data of interest

        @type metavalue: mixed
        @param metavalue: meta value shared by all data of interest

        @rtype: dict
        @return: Returns dictionary of data created by the flowElement that have the specified meta property

        """

        meta_query_output = {}

        properties = self.pipeline.get_properties()

        for flow_element, flow_element_properties in properties.items():
            for propertykey, propertymeta in flow_element_properties.items():
                if metakey.lower() in propertymeta:
                    if propertymeta[metakey.lower()] == metavalue:
                        try:
                            meta_query_output[propertykey] = self.get(flow_element).get(propertykey)                
                        # We are ignoring errors in getWhere as properties could be missing on purpose
                        # They shouldn't throw an error breaking the whole getWhere.
                        except Exception:
                            pass
                        
        return meta_query_output
                        
