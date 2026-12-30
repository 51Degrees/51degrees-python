/* *********************************************************************
 * This Original Work is copyright of 51 Degrees Mobile Experts Limited.
 * Copyright 2019 51 Degrees Mobile Experts Limited, 5 Charlotte Close,
 * Caversham, Reading, Berkshire, United Kingdom RG4 7BY.
 *
 * This Original Work is licensed under the European Union Public Licence (EUPL) 
 * v.1.2 and is subject to its terms as set out below.
 *
 * If a copy of the EUPL was not distributed with this file, You can obtain
 * one at https://opensource.org/licenses/EUPL-1.2.
 *
 * The 'Compatible Licences' set out in the Appendix to the EUPL (as may be
 * amended by the European Commission) shall be deemed incompatible for
 * the purposes of the Work and the provisions of the compatibility
 * clause in Article 5 of the EUPL shall not apply.
 * 
 * If using the Work as, or as part of, a network application, by 
 * including the attribution notice(s) required under Article 5 of the EUPL
 * in the end user terms of the application under an appropriate heading, 
 * such notice(s) shall fulfill the requirements of that article.
 * ********************************************************************* */

/* The native module runs on free-threaded builds of Python, where native
 * calls run on several threads at once with no global interpreter lock.
 *
 * A results object is not safe to use from several threads at once, because
 * reading a value writes into it. Neither is evidence, a string map, a
 * vector, or any other object a caller makes or is given for one request. No
 * call on one takes a lock, and the caller is responsible for thread-safe
 * access. A caller that shares one uses a lock of its own. See
 * https://github.com/51Degrees/specifications/blob/75af6886c37b798e5315e6818e6365449cb32be0/pipeline-specification/features/thread-safety.md#results-instances
 *
 * An engine is shared by every request, and lookups on it run at once. The
 * calls that change the text an engine holds, and those that read it, lock
 * the engine. A configuration can be given to several engines, so its calls
 * lock it. Neither is used by a lookup. The lock is a critical section on
 * the Python object, and builds of Python with the GIL need none, so there
 * it does nothing.
 *
 * - Iterating a string map, with a for loop, iter, iterkeys,
 *   itervalues, iteritems, iterator, key_iterator, or
 *   value_iterator, iterates a copy of the map. The iterator keeps the
 *   copy, so the map can change while it is iterated.
 * - A string map's begin, end, rbegin, rend, find, lower_bound, and
 *   upper_bound are not wrapped. The iterators they return point into
 *   the map between calls and hold no reference to it.
 * - An iterator's distance to another iterator, and subtracting one
 *   iterator from another, are not wrapped. Two iterators of one map
 *   walk two copies, and walking from one copy to the other never ends. */
%{
#ifdef Py_GIL_DISABLED
/* Locks a Python object for the life of this value, unless it is null or a
 * string, which the native code does not change. */
class FiftyOneObjectLock {
public:
	explicit FiftyOneObjectLock(PyObject *object)
		: locked(object != NULL && !PyUnicode_Check(object)) {
		if (locked) {
			PyCriticalSection_Begin(&section, object);
		}
	}
	~FiftyOneObjectLock() {
		if (locked) {
			PyCriticalSection_End(&section);
		}
	}
	FiftyOneObjectLock(const FiftyOneObjectLock &) = delete;
	FiftyOneObjectLock &operator=(const FiftyOneObjectLock &) = delete;
private:
	PyCriticalSection section;
	bool locked;
};
#else
class FiftyOneObjectLock {
public:
	explicit FiftyOneObjectLock(PyObject *) {}
};
#endif
%}

/* The standard library's errors, which a vector call can throw, are
 * raised as Python errors rather than ending the process. */
%define FIFTYONE_STANDARD_CATCHES
	catch(std::out_of_range& e) {
		SWIG_exception(SWIG_IndexError, e.what());
	}
	catch(std::length_error& e) {
		SWIG_exception(SWIG_ValueError, e.what());
	}
	catch(std::bad_alloc& e) {
		SWIG_exception(SWIG_MemoryError, e.what());
	}
	catch(std::exception& e) {
		SWIG_exception(SWIG_RuntimeError, e.what());
	}
%enddef

/* The handling of native exceptions, as in the common Exceptions.i, with the
 * standard library's errors as well. */
%define FIFTYONE_CATCHES
	catch(FatalException& e) {
		SWIG_exception(SWIG_RuntimeError, e.what());
	}
	catch(NotImplementedException& e) {
		SWIG_exception(SWIG_RuntimeError, e.what());
	}
	catch(InvalidPropertyException& e) {
		SWIG_exception(SWIG_RuntimeError, e.what());
	}
	catch(EvidenceException& e) {
		SWIG_exception(SWIG_RuntimeError, e.what());
	}
	catch(TooManyValuesException& e) {
		SWIG_exception(SWIG_RuntimeError, e.what());
	}
	catch(NoValuesAvailableException& e) {
		SWIG_exception(SWIG_RuntimeError, e.what());
	}
	catch(StatusCodeException& e) {
		SWIG_exception(SWIG_RuntimeError, e.what());
	}
	catch(runtime_error& e) {
		SWIG_exception(SWIG_RuntimeError, e.what());
	}
	catch(invalid_argument& e) {
		SWIG_exception(SWIG_ValueError, e.what());
	}
	FIFTYONE_STANDARD_CATCHES
%enddef
%define FIFTYONE_CHECKED(name)
%exception name {
	try {
		$action;
	}
	FIFTYONE_CATCHES
}
%enddef

/* As FIFTYONE_CHECKED, with the given object locked for the call. */
%define FIFTYONE_LOCKED(name, object)
%exception name {
	try {
		FiftyOneObjectLock objectLock(object);
		$action;
	}
	FIFTYONE_CATCHES
}
%enddef

/* Processing. */
FIFTYONE_CHECKED(EngineBase::processBase)
FIFTYONE_CHECKED(EngineIpi::process)
FIFTYONE_CHECKED(EngineIpi::processBase)

/* A string map, which evidence is. */
FIFTYONE_CHECKED(%arg(std::map<std::string, std::string>::__setitem__))
FIFTYONE_CHECKED(%arg(std::map<std::string, std::string>::__delitem__))
FIFTYONE_CHECKED(%arg(std::map<std::string, std::string>::erase))
FIFTYONE_CHECKED(%arg(std::map<std::string, std::string>::clear))
FIFTYONE_CHECKED(%arg(std::map<std::string, std::string>::swap))
FIFTYONE_CHECKED(%arg(std::map<std::string, std::string>::map(map<std::string, std::string> const &)))
FIFTYONE_CHECKED(%arg(std::map<std::string, std::string>::__getitem__))
FIFTYONE_CHECKED(%arg(std::map<std::string, std::string>::__contains__))
FIFTYONE_CHECKED(%arg(std::map<std::string, std::string>::has_key))
FIFTYONE_CHECKED(%arg(std::map<std::string, std::string>::keys))
FIFTYONE_CHECKED(%arg(std::map<std::string, std::string>::values))
FIFTYONE_CHECKED(%arg(std::map<std::string, std::string>::items))
FIFTYONE_CHECKED(%arg(std::map<std::string, std::string>::asdict))
FIFTYONE_CHECKED(%arg(std::map<std::string, std::string>::__len__))
FIFTYONE_CHECKED(%arg(std::map<std::string, std::string>::__bool__))
FIFTYONE_CHECKED(%arg(std::map<std::string, std::string>::__nonzero__))
FIFTYONE_CHECKED(%arg(std::map<std::string, std::string>::size))
FIFTYONE_CHECKED(%arg(std::map<std::string, std::string>::empty))
FIFTYONE_CHECKED(%arg(std::map<std::string, std::string>::count))

/* Each way of iterating a string map iterates a copy of it. The copy is
 * the sequence the iterator keeps, so the map can change meanwhile. */
%pythonprepend std::map<std::string, std::string>::iterator %{
        self = MapStringStringSwig(self)
%}
%pythonprepend std::map<std::string, std::string>::key_iterator %{
        self = MapStringStringSwig(self)
%}
%pythonprepend std::map<std::string, std::string>::value_iterator %{
        self = MapStringStringSwig(self)
%}

/* The calls that return an iterator into the map itself are not
 * wrapped. */
%ignore std::map<std::string, std::string>::begin;
%ignore std::map<std::string, std::string>::end;
%ignore std::map<std::string, std::string>::rbegin;
%ignore std::map<std::string, std::string>::rend;
%ignore std::map<std::string, std::string>::find;
%ignore std::map<std::string, std::string>::lower_bound;
%ignore std::map<std::string, std::string>::upper_bound;

/* Nor are the distance between two iterators and the difference of two
 * iterators, which never return for iterators of two different maps or
 * two copies. Subtracting a number from an iterator is kept. */
%ignore swig::SwigPyIterator::distance(const SwigPyIterator &) const;
%ignore swig::SwigPyIterator::operator-(const SwigPyIterator &) const;

/* incr, decr, and advance move an iterator and return it. The wrapper
 * gives back a new Python object that does not own the iterator, so a
 * call on a temporary iterator left the result pointing at a freed one.
 * Each returns the Python object it was called on instead, which owns
 * the iterator and keeps the map's copy alive. */
%pythonappend swig::SwigPyIterator::incr %{
        val = self
%}
%pythonappend swig::SwigPyIterator::decr %{
        val = self
%}
%pythonappend swig::SwigPyIterator::advance %{
        val = self
%}

/* += and -= move the iterator through advance and return it. The
 * wrapped C++ operators moved the ownership of the iterator to a new
 * Python object, which left any other name for the iterator pointing at
 * a freed one. */
%ignore swig::SwigPyIterator::operator+=;
%ignore swig::SwigPyIterator::operator-=;
%extend swig::SwigPyIterator {
%pythoncode %{
    def __iadd__(self, n):
        return self.advance(n)

    def __isub__(self, n):
        return self.advance(-n)
%}
}

/* A vector's begin, end, rbegin, and rend return iterators that hold no
 * reference to the vector, and its erase and insert take and return
 * such iterators, so none of them is wrapped. Indexing, slices, append,
 * pop, and iterator() remain. */
%ignore std::vector::begin;
%ignore std::vector::end;
%ignore std::vector::rbegin;
%ignore std::vector::rend;
%ignore std::vector::erase;
%ignore std::vector::insert;

/* Nor is erasing a map's item by iterator, as the map's iterators walk
 * a copy. Erasing by key remains. */
%ignore std::map<std::string, std::string>::erase(iterator);
%ignore std::map<std::string, std::string>::erase(iterator, iterator);

/* Every call on a vector. Iterating a vector iterates a copy of it, so the
 * vector can change while it is iterated. */
FIFTYONE_CHECKED(std::vector::__getitem__)
FIFTYONE_CHECKED(std::vector::front)
FIFTYONE_CHECKED(std::vector::back)
FIFTYONE_CHECKED(std::vector::__nonzero__)
FIFTYONE_CHECKED(std::vector::__bool__)
FIFTYONE_CHECKED(std::vector::__len__)
FIFTYONE_CHECKED(std::vector::__getslice__)
FIFTYONE_CHECKED(std::vector::__setslice__)
FIFTYONE_CHECKED(std::vector::__delslice__)
FIFTYONE_CHECKED(std::vector::__delitem__)
FIFTYONE_CHECKED(std::vector::__setitem__)
FIFTYONE_CHECKED(std::vector::pop)
FIFTYONE_CHECKED(std::vector::append)
FIFTYONE_CHECKED(std::vector::empty)
FIFTYONE_CHECKED(std::vector::size)
FIFTYONE_CHECKED(std::vector::clear)
FIFTYONE_CHECKED(std::vector::pop_back)
FIFTYONE_CHECKED(std::vector::resize)
FIFTYONE_CHECKED(std::vector::reserve)
FIFTYONE_CHECKED(std::vector::capacity)
FIFTYONE_CHECKED(std::vector::push_back)
FIFTYONE_CHECKED(std::vector::assign)
FIFTYONE_CHECKED(std::vector::swap)
FIFTYONE_CHECKED(%arg(std::vector<std::string>::vector(vector<std::string> const &)))
FIFTYONE_CHECKED(%arg(std::vector<uint32_t>::vector(vector<uint32_t> const &)))
FIFTYONE_CHECKED(%arg(std::vector<uint8_t>::vector(vector<uint8_t> const &)))
FIFTYONE_CHECKED(%arg(std::vector<WeightedValue<std::string>>::vector(vector<WeightedValue<std::string>> const &)))
FIFTYONE_CHECKED(%arg(std::vector<WeightedValue<std::vector<uint8_t>>>::vector(vector<WeightedValue<std::vector<uint8_t>>> const &)))
FIFTYONE_CHECKED(%arg(std::vector<WeightedValue<bool>>::vector(vector<WeightedValue<bool>> const &)))
FIFTYONE_CHECKED(%arg(std::vector<WeightedValue<int>>::vector(vector<WeightedValue<int>> const &)))
FIFTYONE_CHECKED(%arg(std::vector<WeightedValue<double>>::vector(vector<WeightedValue<double>> const &)))
%pythonprepend std::vector::iterator %{
        self = self[:]
%}

/* A call that changes a vector copies a vector passed to it first, so a
 * vector assigned into itself reads its old items. */
%pythonprepend std::vector::__setitem__ %{
        args = tuple(a[:] if isinstance(a, type(self)) else a
                     for a in args)
%}
%pythonprepend std::vector::__setslice__ %{
        args = tuple(a[:] if isinstance(a, type(self)) else a
                     for a in args)
%}

/* A vector made with a size the library cannot hold raises an error. */
%exception std::vector::vector {
	try {
		$action;
	}
	FIFTYONE_STANDARD_CATCHES
}

/* A configuration's temporary directories are a vector, so setting
 * them while another thread reads them freed memory the reader used.
 * Both calls lock the configuration. */
FIFTYONE_LOCKED(ConfigBase::setTempDirectories, swig_obj[0])
FIFTYONE_LOCKED(ConfigBase::getTempDirectories, swig_obj[0])

/* Every other setter and getter of a configuration locks it too, so
 * an engine made from it reads none of it while another thread
 * changes it. */
FIFTYONE_LOCKED(ConfigBase::getConcurrency, swig_obj[0])
FIFTYONE_LOCKED(ConfigBase::getReuseTempFile, swig_obj[0])
FIFTYONE_LOCKED(ConfigBase::getUseTempFile, swig_obj[0])
FIFTYONE_LOCKED(ConfigBase::getUseUpperPrefixHeaders, swig_obj[0])
FIFTYONE_LOCKED(ConfigBase::setReuseTempFile, swig_obj[0])
FIFTYONE_LOCKED(ConfigBase::setUseTempFile, swig_obj[0])
FIFTYONE_LOCKED(ConfigBase::setUseUpperPrefixHeaders, swig_obj[0])
FIFTYONE_LOCKED(ConfigIpi::getComponents, swig_obj[0])
FIFTYONE_LOCKED(ConfigIpi::getConcurrency, swig_obj[0])
FIFTYONE_LOCKED(ConfigIpi::getGraph, swig_obj[0])
FIFTYONE_LOCKED(ConfigIpi::getGraphs, swig_obj[0])
FIFTYONE_LOCKED(ConfigIpi::getMaps, swig_obj[0])
FIFTYONE_LOCKED(ConfigIpi::getProfileGroups, swig_obj[0])
FIFTYONE_LOCKED(ConfigIpi::getProfileOffsets, swig_obj[0])
FIFTYONE_LOCKED(ConfigIpi::getProfiles, swig_obj[0])
FIFTYONE_LOCKED(ConfigIpi::getProperties, swig_obj[0])
FIFTYONE_LOCKED(ConfigIpi::getPropertyTypes, swig_obj[0])
FIFTYONE_LOCKED(ConfigIpi::getStrings, swig_obj[0])
FIFTYONE_LOCKED(ConfigIpi::getValues, swig_obj[0])
FIFTYONE_LOCKED(ConfigIpi::setBalanced, swig_obj[0])
FIFTYONE_LOCKED(ConfigIpi::setBalancedTemp, swig_obj[0])
FIFTYONE_LOCKED(ConfigIpi::setConcurrency, swig_obj[0])
FIFTYONE_LOCKED(ConfigIpi::setHighPerformance, swig_obj[0])
FIFTYONE_LOCKED(ConfigIpi::setLowMemory, swig_obj[0])
FIFTYONE_LOCKED(ConfigIpi::setMaxPerformance, swig_obj[0])

/* An engine's licence key and update URL are strings that its setters
 * replace, so the calls that set or read them lock the engine. */
FIFTYONE_LOCKED(EngineBase::setLicenseKey, swig_obj[0])
FIFTYONE_LOCKED(EngineBase::setDataUpdateUrl, swig_obj[0])
FIFTYONE_LOCKED(EngineBase::getDataUpdateUrl, swig_obj[0])
FIFTYONE_LOCKED(EngineBase::getAutomaticUpdatesEnabled, swig_obj[0])

/* An engine copies its configuration while it is made, so making one
 * locks the configuration, as its setters and getters do. */
FIFTYONE_LOCKED(EngineIpi::EngineIpi, swig_obj[1])

/* A weighted value. */
FIFTYONE_CHECKED(WeightedValue::getValue)
FIFTYONE_CHECKED(WeightedValue::setValue)
FIFTYONE_CHECKED(WeightedValue::getWeight)
FIFTYONE_CHECKED(WeightedValue::getShortRawWeight)
FIFTYONE_CHECKED(WeightedValue::setShortRawWeight)

/* getMetaData returns an object that belongs to the engine, and keeps
 * the Python object of the engine it came from, so the engine outlives
 * it. getKeys returns a copy of the engine's key list, which the caller
 * owns and can change without changing the engine. */
%pythonappend EngineBase::getMetaData %{
        if val is not None:
            val._fiftyone_owner = self
%}
%pythonappend EngineBase::getKeys %{
        if val is not None:
            val = val[:]
%}

/* A weighted list's items are returned as copies that the caller owns.
 * SWIG returned a reference into the list, which a later change to the
 * list could free while the caller still held the item. */
%define FIFTYONE_COPIED_ITEM(T)
%typemap(out) const WeightedValue< T > & {
  $result = SWIG_NewPointerObj(new WeightedValue< T >(*$1),
    $descriptor(WeightedValue< T > *), SWIG_POINTER_OWN);
}
%enddef
FIFTYONE_COPIED_ITEM(std::string)
FIFTYONE_COPIED_ITEM(std::vector<uint8_t>)
FIFTYONE_COPIED_ITEM(bool)
FIFTYONE_COPIED_ITEM(int)
FIFTYONE_COPIED_ITEM(double)

/* The configuration's getters return objects that belong to it. Each
 * keeps the Python object of the configuration it came from. */
%pythonappend ConfigIpi::getComponents %{
        if val is not None:
            val._fiftyone_owner = self
%}
%pythonappend ConfigIpi::getGraph %{
        if val is not None:
            val._fiftyone_owner = self
%}
%pythonappend ConfigIpi::getGraphs %{
        if val is not None:
            val._fiftyone_owner = self
%}
%pythonappend ConfigIpi::getMaps %{
        if val is not None:
            val._fiftyone_owner = self
%}
%pythonappend ConfigIpi::getProfileGroups %{
        if val is not None:
            val._fiftyone_owner = self
%}
%pythonappend ConfigIpi::getProfileOffsets %{
        if val is not None:
            val._fiftyone_owner = self
%}
%pythonappend ConfigIpi::getProfiles %{
        if val is not None:
            val._fiftyone_owner = self
%}
%pythonappend ConfigIpi::getProperties %{
        if val is not None:
            val._fiftyone_owner = self
%}
%pythonappend ConfigIpi::getPropertyTypes %{
        if val is not None:
            val._fiftyone_owner = self
%}
%pythonappend ConfigIpi::getStrings %{
        if val is not None:
            val._fiftyone_owner = self
%}
%pythonappend ConfigIpi::getValues %{
        if val is not None:
            val._fiftyone_owner = self
%}

/* Every read of a results object. */
%define FIFTYONE_CHECKED_RESULTS(class)
FIFTYONE_CHECKED(class::containsProperty)
FIFTYONE_CHECKED(class::getAvailableProperties)
FIFTYONE_CHECKED(class::getProperties)
FIFTYONE_CHECKED(class::getPropertyName)
FIFTYONE_CHECKED(class::getValueAsBool)
FIFTYONE_CHECKED(class::getValueAsDouble)
FIFTYONE_CHECKED(class::getValueAsInteger)
FIFTYONE_CHECKED(class::getValueAsStrictBool)
FIFTYONE_CHECKED(class::getValueAsStrictDouble)
FIFTYONE_CHECKED(class::getValueAsStrictInteger)
FIFTYONE_CHECKED(class::getValueAsString)
FIFTYONE_CHECKED(class::getValues)
FIFTYONE_CHECKED(class::copyValueAsUTF8String)
FIFTYONE_CHECKED(class::getTargetIpAddress)
FIFTYONE_CHECKED(class::getValueAsIpAddress)
FIFTYONE_CHECKED(class::getValueAsUTF8String)
FIFTYONE_CHECKED(class::getValuesAsWeightedBoolList)
FIFTYONE_CHECKED(class::getValuesAsWeightedDoubleList)
FIFTYONE_CHECKED(class::getValuesAsWeightedIntegerList)
FIFTYONE_CHECKED(class::getValuesAsWeightedStringList)
FIFTYONE_CHECKED(class::getValuesAsWeightedUTF8StringList)
FIFTYONE_CHECKED(class::getValuesAsWeightedWKTStringList)
%enddef
FIFTYONE_CHECKED_RESULTS(ResultsBase)
FIFTYONE_CHECKED_RESULTS(ResultsIpi)
