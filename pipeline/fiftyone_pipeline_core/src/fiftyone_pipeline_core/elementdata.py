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

import functools
import inspect

from .messages import Messages


def _own_attribute(instance, name, default=None):
    """!
    An attribute set on the instance or its class, read without the
    instance's __getattr__, which some classes here use to read properties.
    It does not read the instance's __dict__, because on a free-threaded
    build of Python building that dict on each request makes threads wait
    for each other.
    """
    try:
        return object.__getattribute__(instance, name)
    except AttributeError:
        return default


class _CheckedDictWrites(object):

    """!
    The write methods of a dict, each of which calls _check_writable first,
    so a dict that holds Element Data values refuses writes once the
    FlowElement that writes them has finished. Reads are the dict's own.
    """

    # The class this is mixed into gives _check_writable and the dict's own
    # methods, which pylint cannot see from here.
    # pylint: disable=no-member

    __slots__ = ()

    def __setitem__(self, key, value):
        self._check_writable(key)
        super(_CheckedDictWrites, self).__setitem__(key, value)

    def __delitem__(self, key):
        self._check_writable(key)
        super(_CheckedDictWrites, self).__delitem__(key)

    def __ior__(self, other):
        self._check_writable("|=")
        return super(_CheckedDictWrites, self).__ior__(other)

    def update(self, *args, **kwargs):
        self._check_writable("update")
        super(_CheckedDictWrites, self).update(*args, **kwargs)

    def pop(self, *args):
        self._check_writable(args[0] if args else "pop")
        return super(_CheckedDictWrites, self).pop(*args)

    def popitem(self):
        self._check_writable("popitem")
        return super(_CheckedDictWrites, self).popitem()

    def setdefault(self, key, default=None):
        self._check_writable(key)
        return super(_CheckedDictWrites, self).setdefault(key, default)

    def clear(self):
        self._check_writable("clear")
        super(_CheckedDictWrites, self).clear()


class _ContentsDict(_CheckedDictWrites, dict):

    """!
    The contents of Element Data that keeps its values in a dict. A write
    raises once the FlowElement that writes the data has finished, as a
    write to the data itself does. A copy is a plain dict.
    """

    __slots__ = ("_owner",)

    def __init__(self, owner, values):
        dict.__init__(self, values)
        self._owner = owner

    def _check_writable(self, name):
        self._owner._check_writable(name)

    def __reduce_ex__(self, protocol):
        return (dict, (dict(self),))


class _FlowDataDict(_CheckedDictWrites, dict):

    """!
    A dict that holds what a FlowData has been given, being its ElementData,
    its errors or its Evidence. A write raises once the FlowData has
    finished processing. A copy is a plain dict.
    """

    __slots__ = ("_flowdata", "_what")

    def __init__(self, flowdata, what, values=()):
        dict.__init__(self, values)
        self._flowdata = flowdata
        self._what = what

    def _check_writable(self, name):
        # Read from the FlowData's own fields, because FlowData treats an
        # attribute it does not have as the key of ElementData.
        if _own_attribute(self._flowdata, "processed"):
            raise Exception(Messages.FLOW_DATA_FINISHED.format(self._what))

    def __reduce_ex__(self, protocol):
        return (dict, (dict(self),))


def _get_contents(data):
    return _own_attribute(data, "_contents")


def _set_contents(data, values):
    data._contents = _ContentsDict(data, values)


# The contents property of the Element Data classes that keep their values
# in a dict. Setting it keeps a copy, which refuses writes once finished.
_contents_property = property(
    _get_contents, _set_contents,
    doc="The values, keyed by property name. Written only while the "
        "FlowElement that provides the data processes.")


def _open_while_closing(close):

    # Releasing what the data holds is not a write to it, so a close method
    # runs with the data open for writing, and finished again afterwards.
    @functools.wraps(close)
    def opened(self, *args, **kwargs):
        finished = self._finished
        object.__setattr__(self, "_finished", False)
        try:
            return close(self, *args, **kwargs)
        finally:
            object.__setattr__(self, "_finished", finished)

    opened._opens_data = True
    return opened


def _answering_set_values(get):

    # A value a sharing FlowElement set is given in place of the one get
    # would read, so every data type answers it without a change of its own.
    @functools.wraps(get)
    def answering(self, key, *args, **kwargs):
        set_values = self._set_values
        if set_values and isinstance(key, str):
            name = key.lower()
            if name in set_values:
                self._check_readable(key)
                return set_values[name]
        return get(self, key, *args, **kwargs)

    answering._answers_set_values = True
    return answering


class ElementData(object):

    """!
    Core ElementData class
    Stores information created by a FlowElement based on FlowData.
    Stored in FlowData

    An instance is written only by the Flow Element that provides it, or by
    the Flow Elements that share it, and only while they process. Once they
    have finished, it is not written again, apart from lazy properties, so it
    is safe to read from several threads at once, as its values are Python's
    own managed data. The Flow Data that holds it is still used by one thread
    at a time.

    The exception is Element Data that reads its values from a results
    instance, such as an on-premise engine's, which references unmanaged
    memory. Multi-threaded access to a results instance is not supported, for
    performance reasons, so such Element Data is not safe to use from several
    threads at once. It takes no lock to make those reads safe. The caller is
    responsible for thread-safe access, and either gives each thread its own
    Flow Data or coordinates its own access.

    A subclass that holds something to release, such as native results,
    gives itself a close method. Closing is not a write, so close may set
    the data's attributes even once it is finished, whether it is called
    directly or by FlowData.close.

    A FlowElement may take its instances from an ElementDataPool, and
    closing the FlowData gives them back for a later request to reuse. An
    instance given back is closed for reading, and a later request gets a
    copy of it rather than the instance itself. So a reference kept after
    the FlowData is closed raises when it is read, and never reads another
    request's values.

    A FlowElement that shares the data sets a value in it with set_value,
    through FlowData.set_value. get, and so attribute access and [], then
    give that value in place of the one the data would read, including in a
    get a subclass defines. Data that keeps its values in a contents dict
    holds the value there too, so as_dictionary() and contents give it.

    """

    def __init_subclass__(cls, **kwargs):

        # A close method a subclass defines or inherits runs with the data
        # open. Read without binding, so a static method is left alone.
        super(ElementData, cls).__init_subclass__(**kwargs)
        close = inspect.getattr_static(cls, "close", None)
        if inspect.isfunction(close) and \
                not getattr(close, "_opens_data", False):
            cls.close = _open_while_closing(close)
        # A get a subclass defines gives the values set_value set first.
        get = cls.__dict__.get("get")
        if inspect.isfunction(get) and \
                not getattr(get, "_answers_set_values", False):
            cls.get = _answering_set_values(get)

    def __init__(self, flow_element):

        """!
        Constructor for ElementData

        @type flow_element: FlowElement
        @param flow_element: FlowElement that data has been created by

        """

        self.flow_element = flow_element

    # Set once the FlowElement that writes the data has finished processing,
    # and cleared while one that shares the instance processes. A class
    # default, so data whose constructor does not call this one has it too.
    _finished = False

    # Set once the instance has been given back to an ElementDataPool, when
    # its FlowData has closed. A read then raises. The pool hands a later
    # request a copy, so this instance is never opened again.
    _closed_for_reading = False

    # The values set_value set, keyed by property name in lower case, or
    # None when there are none.
    _set_values = None

    def __setattr__(self, name, value):

        """!
        Set an attribute, unless the FlowElement that writes the data has
        finished processing, when a public attribute cannot be set. Names
        starting with an underscore hold the data's own state, such as
        values kept once read, and are not writes.

        @raise Exception: when the FlowElement has finished processing
        """

        if self._finished and not name.startswith("_"):
            self._raise_finished(name)
        object.__setattr__(self, name, value)

    def _check_writable(self, name):

        """!
        Raise unless the FlowElement that writes the data is processing. A
        write method calls this first.

        @type name: str
        @param name: what is being written, for the message
        @raise Exception: when the FlowElement has finished processing
        """

        if self._finished:
            self._raise_finished(name)

    def _raise_finished(self, name):
        flow_element = self.__dict__.get("flow_element")
        key = getattr(flow_element, "datakey", "")
        raise Exception(Messages.ELEMENT_DATA_FINISHED.format(name, key))

    def _clear(self):

        """!
        Ready an instance taken from an ElementDataPool for a new request,
        open for writing. A class with values of its own overrides this to
        drop them as well, so that none of the last request's remain.
        """

        self._finished = False
        self._set_values = None

    def set_value(self, name, value):

        """!
        Set the property name to value, for a FlowElement that shares this
        data, which calls FlowData.set_value rather than this. get gives the
        value in place of the one the data would read, comparing names
        without regard to case. Data that keeps its values in a contents
        dict holds the value there too, under the name in lower case.

        @type name: str
        @param name: the property name
        @type value: mixed
        @param value: the value, as get gives it
        @rtype: bool
        @return: True, as the data holds the value
        @raise Exception: when no FlowElement that writes the data is
        processing

        """

        self._check_writable(name)
        if self._set_values is None:
            self._set_values = {}
        self._set_values[name.lower()] = value
        contents = _get_contents(self)
        if contents is not None:
            contents[name.lower()] = value
        return True

    def _check_readable(self, key):

        """!
        Raise if the instance has gone back to its FlowElement's pool, so a
        reference kept after its FlowData closed reads nothing.

        @type key: str
        @param key: what is being read, for the message
        @raise Exception: when the FlowData has been closed
        """

        if self._closed_for_reading:
            flow_element = self.__dict__.get("flow_element")
            raise Exception(Messages.ELEMENT_DATA_CLOSED.format(
                key, getattr(flow_element, "datakey", "")))

    @_answering_set_values
    def get(self, key):

        """!
        Get a value from the elementData contents, or the value set_value
        set for it. Proxy for the ElementData.getInternal method

        @type key: str
        @param: key

        @rtype: mixed
        @return: Returns specified property from the data
        @raise Exception: when the FlowData has been closed and the data
        has gone back to its FlowElement's pool

        """

        self._check_readable(key)
        return self.get_internal(key.lower())

    def __getattr__(self, key):

        """!
        Magic getter for a property from the data
        Allowing  user to write for example Data.IsMobile rather than Data.get("IsMobile)

        @type key: str
        @param key: property

        @rtype: mixed
        @return: Returns specified property from the data
        """

        return self.get(key)

    def __getitem__(self, flow_element_key):
    
        """!
        Magic method in Python, which when used in a class, allows its instances to use the [] (indexer) operators.
        For example, instead of `flowdata.get("device")` you can use `flowdata["device"]`

        @type flow_element_key: string
        @param flow_element_key: datakey of the FlowElement that created the data of interest

        @rtype: ElementData
        
        """

        return self.get(flow_element_key)
		
    def get_internal(self, key):
        
        """!
        Returns the requested property from the data
        Overridden by specific ElementData instances.

        @type key: str
        @param key: property

        @rtype: mixed
        @return: Returns Requested property from data
        """

        return

    def get_properties(self):

        """!
        Proxy to the data's flowElement properties.
        Gets the FlowElement.properties of the parent FlowElement.

        @rtype: DataPropertyDictionary
        @return: Returns dictionary of the parent FlowElement's properties
        """

        return self.flow_element.get_properties()
