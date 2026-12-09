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

/* Free-threaded Python runs native calls on several threads at once, with no
 * global interpreter lock. A native evidence or results object is not safe
 * to use from two threads at once. Processing reads every item of the
 * evidence and rebuilds its array, a change to the evidence's items frees
 * map entries, and reading a value writes into the results. So the calls
 * below lock the Python wrapper of the object they use, with a per-object
 * critical section, for the length of the call.
 * - Every process call locks the evidence it is given.
 * - These calls that change the items of a string map, which evidence is,
 *   lock that map: setting, deleting and erasing an item, clear, and swap.
 *   Swap changes both maps, so it locks the map it is called on and the map
 *   it is given together.
 * - These calls that read a string map lock it: getting an item, keys,
 *   values, items, asdict, the length, the truth value, size, empty, count,
 *   has_key, and the membership test. Copying a map locks the map copied.
 *   Getting an item copies the value while the map is locked, because the
 *   value is read after the call.
 * - Every call that reads a results object locks it.
 * - Iterating a string map, with a for loop, iter, iterkeys,
 *   itervalues, iteritems, iterator, key_iterator, or
 *   value_iterator, iterates a copy of the map taken by the locked
 *   copy constructor. The iterator keeps the copy, so a change to the
 *   map on another thread cannot reach it.
 * - A string map's begin, end, rbegin, rend, find, lower_bound, and
 *   upper_bound are not wrapped. The iterators they return point into
 *   the map between calls and hold no reference to it, so no lock can
 *   cover them.
 * - An iterator's distance to another iterator, and subtracting one
 *   iterator from another, are not wrapped. Two iterators of one map
 *   walk two copies, and walking from one copy to the other never ends.
 * No other call on a map is locked. Calls on different objects never
 * wait for each other, and the engine itself is not locked, so lookups
 * on different evidence run at once. Builds of Python with the GIL need
 * no lock, so there it does nothing. */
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
/* Locks two Python objects together for the life of this value, with the
 * critical section Python provides for two objects, which cannot deadlock
 * with another thread locking the same two. */
class FiftyOneObjectLock2 {
public:
	FiftyOneObjectLock2(PyObject *first, PyObject *second) {
		PyCriticalSection2_Begin(&section, first, second);
	}
	~FiftyOneObjectLock2() {
		PyCriticalSection2_End(&section);
	}
	FiftyOneObjectLock2(const FiftyOneObjectLock2 &) = delete;
	FiftyOneObjectLock2 &operator=(const FiftyOneObjectLock2 &) = delete;
private:
	PyCriticalSection2 section;
};
#else
class FiftyOneObjectLock {
public:
	explicit FiftyOneObjectLock(PyObject *) {}
};
class FiftyOneObjectLock2 {
public:
	FiftyOneObjectLock2(PyObject *, PyObject *) {}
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
 * given object locked for the call. */
%define FIFTYONE_LOCKED(name, object)
%exception name {
	try {
		FiftyOneObjectLock objectLock(object);
		$action;
	}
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
}
%enddef

/* As FIFTYONE_LOCKED, with two objects locked together for the call. */
%define FIFTYONE_LOCKED2(name, first, second)
%exception name {
	try {
		FiftyOneObjectLock2 objectLock(first, second);
		$action;
	}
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
}
%enddef

/* As FIFTYONE_LOCKED, for a call that returns a string by reference into the
 * object. The value is copied while the object is locked, because the
 * reference is read after the call, when another thread may change it. The
 * copy is the calling thread's own and lives until its next such call. */
%define FIFTYONE_LOCKED_COPY(name, object)
%exception name {
	try {
		FiftyOneObjectLock objectLock(object);
		$action;
		static thread_local std::string fiftyoneLockedCopy;
		fiftyoneLockedCopy = *result;
		result = &fiftyoneLockedCopy;
	}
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
}
%enddef

/* Processing locks the evidence, the second argument. */
FIFTYONE_LOCKED(EngineBase::processBase, swig_obj[1])
FIFTYONE_LOCKED(EngineIpi::process, swig_obj[1])
FIFTYONE_LOCKED(EngineIpi::processBase, swig_obj[1])

/* Every change to the items of a string map, which evidence is, locks the
 * map, so it cannot change while a process call reads it. */
FIFTYONE_LOCKED(%arg(std::map<std::string, std::string>::__setitem__), swig_obj[0])
FIFTYONE_LOCKED(%arg(std::map<std::string, std::string>::__delitem__), swig_obj[0])
FIFTYONE_LOCKED(%arg(std::map<std::string, std::string>::erase), swig_obj[0])
FIFTYONE_LOCKED(%arg(std::map<std::string, std::string>::clear), swig_obj[0])
FIFTYONE_LOCKED2(%arg(std::map<std::string, std::string>::swap), swig_obj[0], swig_obj[1])

/* These reads of a string map lock it, so they never walk the map while
 * another thread changes it. Copying a map locks the map copied, the first
 * argument of the copy constructor. */
FIFTYONE_LOCKED(%arg(std::map<std::string, std::string>::map(map<std::string, std::string> const &)), swig_obj[0])
FIFTYONE_LOCKED_COPY(%arg(std::map<std::string, std::string>::__getitem__), swig_obj[0])
FIFTYONE_LOCKED(%arg(std::map<std::string, std::string>::__contains__), swig_obj[0])
FIFTYONE_LOCKED(%arg(std::map<std::string, std::string>::has_key), swig_obj[0])
FIFTYONE_LOCKED(%arg(std::map<std::string, std::string>::keys), swig_obj[0])
FIFTYONE_LOCKED(%arg(std::map<std::string, std::string>::values), swig_obj[0])
FIFTYONE_LOCKED(%arg(std::map<std::string, std::string>::items), swig_obj[0])
FIFTYONE_LOCKED(%arg(std::map<std::string, std::string>::asdict), swig_obj[0])
FIFTYONE_LOCKED(%arg(std::map<std::string, std::string>::__len__), swig_obj[0])
FIFTYONE_LOCKED(%arg(std::map<std::string, std::string>::__bool__), swig_obj[0])
FIFTYONE_LOCKED(%arg(std::map<std::string, std::string>::__nonzero__), swig_obj[0])
FIFTYONE_LOCKED(%arg(std::map<std::string, std::string>::size), swig_obj[0])
FIFTYONE_LOCKED(%arg(std::map<std::string, std::string>::empty), swig_obj[0])
FIFTYONE_LOCKED(%arg(std::map<std::string, std::string>::count), swig_obj[0])

/* Each way of iterating a string map iterates a copy of it. The copy is
 * taken by the locked copy constructor and is the sequence the iterator
 * keeps. */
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

%{
#include <type_traits>
/* Copies the item a vector call returns by reference while the vector
 * is still locked, because SWIG reads the item after the call. Calls
 * that return anything else are left as they are. */
template <class Vec, class Item>
inline void fiftyoneCopyItem(Item *&result, typename std::enable_if<
		std::is_same<typename std::remove_const<Item>::type,
			typename Vec::value_type>::value>::type * = 0) {
	static thread_local typename Vec::value_type fiftyoneItemCopy;
	fiftyoneItemCopy = *result;
	result = &fiftyoneItemCopy;
}
template <class Vec, class Other>
inline void fiftyoneCopyItem(Other &, ...) {}
%}

/* Every call on a vector locks it, as for the string map: the reads,
 * the changes, and slices. __getitem__, front, and back also copy the
 * item while the vector is locked. Swap locks both vectors, and copying
 * a vector locks the vector copied. Iterating a vector iterates a copy
 * taken by a locked slice, so a change to the vector cannot reach the
 * iterator. */
%define FIFTYONE_LOCKED_ITEM(name)
%exception name {
	try {
		FiftyOneObjectLock objectLock(swig_obj[0]);
		$action;
		fiftyoneCopyItem<std::decay<decltype(*arg1)>::type>(result);
	}
	catch(std::invalid_argument& e) {
		SWIG_exception(SWIG_ValueError, e.what());
	}
	FIFTYONE_STANDARD_CATCHES
}
%enddef
FIFTYONE_LOCKED_ITEM(std::vector::__getitem__)
FIFTYONE_LOCKED_ITEM(std::vector::front)
FIFTYONE_LOCKED_ITEM(std::vector::back)
FIFTYONE_LOCKED(std::vector::__nonzero__, swig_obj[0])
FIFTYONE_LOCKED(std::vector::__bool__, swig_obj[0])
FIFTYONE_LOCKED(std::vector::__len__, swig_obj[0])
FIFTYONE_LOCKED(std::vector::__getslice__, swig_obj[0])
FIFTYONE_LOCKED(std::vector::__setslice__, swig_obj[0])
FIFTYONE_LOCKED(std::vector::__delslice__, swig_obj[0])
FIFTYONE_LOCKED(std::vector::__delitem__, swig_obj[0])
FIFTYONE_LOCKED(std::vector::__setitem__, swig_obj[0])
FIFTYONE_LOCKED(std::vector::pop, swig_obj[0])
FIFTYONE_LOCKED(std::vector::append, swig_obj[0])
FIFTYONE_LOCKED(std::vector::empty, swig_obj[0])
FIFTYONE_LOCKED(std::vector::size, swig_obj[0])
FIFTYONE_LOCKED(std::vector::clear, swig_obj[0])
FIFTYONE_LOCKED(std::vector::pop_back, swig_obj[0])
FIFTYONE_LOCKED(std::vector::resize, swig_obj[0])
FIFTYONE_LOCKED(std::vector::reserve, swig_obj[0])
FIFTYONE_LOCKED(std::vector::capacity, swig_obj[0])
FIFTYONE_LOCKED(std::vector::push_back, swig_obj[0])
FIFTYONE_LOCKED(std::vector::assign, swig_obj[0])
FIFTYONE_LOCKED2(std::vector::swap, swig_obj[0], swig_obj[1])
FIFTYONE_LOCKED(%arg(std::vector<std::string>::vector(vector<std::string> const &)), swig_obj[0])
FIFTYONE_LOCKED(%arg(std::vector<uint32_t>::vector(vector<uint32_t> const &)), swig_obj[0])
FIFTYONE_LOCKED(%arg(std::vector<uint8_t>::vector(vector<uint8_t> const &)), swig_obj[0])
FIFTYONE_LOCKED(%arg(std::vector<WeightedValue<std::string>>::vector(vector<WeightedValue<std::string>> const &)), swig_obj[0])
FIFTYONE_LOCKED(%arg(std::vector<WeightedValue<std::vector<uint8_t>>>::vector(vector<WeightedValue<std::vector<uint8_t>>> const &)), swig_obj[0])
FIFTYONE_LOCKED(%arg(std::vector<WeightedValue<bool>>::vector(vector<WeightedValue<bool>> const &)), swig_obj[0])
FIFTYONE_LOCKED(%arg(std::vector<WeightedValue<int>>::vector(vector<WeightedValue<int>> const &)), swig_obj[0])
FIFTYONE_LOCKED(%arg(std::vector<WeightedValue<double>>::vector(vector<WeightedValue<double>> const &)), swig_obj[0])
%pythonprepend std::vector::iterator %{
        self = self[:]
%}

/* A call that reads a vector passed to it copies that vector first, by
 * its locked slice, so another thread changing it cannot reach the
 * call, and a vector assigned into itself reads its old items. */
%pythonprepend std::vector::__setitem__ %{
        args = tuple(a[:] if isinstance(a, type(self))
                     else a._fiftyone_copy()
                     if hasattr(a, "_fiftyone_copy")
                     else [b._fiftyone_copy()
                           if hasattr(b, "_fiftyone_copy") else b
                           for b in a]
                     if isinstance(a, (list, tuple))
                     else a for a in args)
%}
%pythonprepend std::vector::__setslice__ %{
        args = tuple(a[:] if isinstance(a, type(self))
                     else a._fiftyone_copy()
                     if hasattr(a, "_fiftyone_copy")
                     else [b._fiftyone_copy()
                           if hasattr(b, "_fiftyone_copy") else b
                           for b in a]
                     if isinstance(a, (list, tuple))
                     else a for a in args)
%}
%pythonprepend RequiredPropertiesConfig::RequiredPropertiesConfig %{
        args = tuple(a[:] if isinstance(a, VectorStringSwig) else a
                     for a in args)
%}
%pythonprepend ConfigBase::setTempDirectories %{
        if isinstance(tempDirs, VectorStringSwig):
            tempDirs = tempDirs[:]
%}
%pythonprepend WeightedValue< std::vector< uint8_t > >::setValue %{
        if isinstance(v, UTF8StringSwig):
            v = v[:]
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

/* A weighted value read from a list is an object any thread can hold.
 * Each of its calls locks it. A list call that takes a value, or a
 * Python list or tuple of values, copies each value first, by
 * _fiftyone_copy, which locks the value, so the list never reads a
 * value another thread is changing. */
FIFTYONE_LOCKED(WeightedValue::getValue, swig_obj[0])
FIFTYONE_LOCKED(WeightedValue::setValue, swig_obj[0])
FIFTYONE_LOCKED(WeightedValue::getWeight, swig_obj[0])
FIFTYONE_LOCKED(WeightedValue::getShortRawWeight, swig_obj[0])
FIFTYONE_LOCKED(WeightedValue::setShortRawWeight, swig_obj[0])
FIFTYONE_LOCKED(WeightedValue::_fiftyone_copy, swig_obj[0])
%newobject WeightedValue::_fiftyone_copy;
%define FIFTYONE_VALUE_COPY(T)
%extend WeightedValue< T > {
	WeightedValue< T > *_fiftyone_copy() const {
		return new WeightedValue< T >(*$self);
	}
}
%enddef
FIFTYONE_VALUE_COPY(std::string)
FIFTYONE_VALUE_COPY(std::vector<uint8_t>)
FIFTYONE_VALUE_COPY(bool)
FIFTYONE_VALUE_COPY(int)
FIFTYONE_VALUE_COPY(double)
%pythonprepend std::vector::append %{
        if hasattr(x, "_fiftyone_copy"):
            x = x._fiftyone_copy()
%}
%pythonprepend std::vector::push_back %{
        if hasattr(x, "_fiftyone_copy"):
            x = x._fiftyone_copy()
%}
%pythonprepend std::vector::assign %{
        if hasattr(x, "_fiftyone_copy"):
            x = x._fiftyone_copy()
%}
%pythonprepend std::vector::resize %{
        args = tuple(a._fiftyone_copy() if hasattr(a, "_fiftyone_copy")
                     else a for a in args)
%}
%pythonprepend std::vector::vector %{
        args = tuple(a._fiftyone_copy() if hasattr(a, "_fiftyone_copy")
                     else [b._fiftyone_copy()
                           if hasattr(b, "_fiftyone_copy") else b
                           for b in a]
                     if isinstance(a, (list, tuple))
                     else a for a in args)
%}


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

/* Every read of a results object locks it. */
%define FIFTYONE_LOCKED_RESULTS(class)
FIFTYONE_LOCKED(class::containsProperty, swig_obj[0])
FIFTYONE_LOCKED(class::getAvailableProperties, swig_obj[0])
FIFTYONE_LOCKED(class::getProperties, swig_obj[0])
FIFTYONE_LOCKED(class::getPropertyName, swig_obj[0])
FIFTYONE_LOCKED(class::getValueAsBool, swig_obj[0])
FIFTYONE_LOCKED(class::getValueAsDouble, swig_obj[0])
FIFTYONE_LOCKED(class::getValueAsInteger, swig_obj[0])
FIFTYONE_LOCKED(class::getValueAsStrictBool, swig_obj[0])
FIFTYONE_LOCKED(class::getValueAsStrictDouble, swig_obj[0])
FIFTYONE_LOCKED(class::getValueAsStrictInteger, swig_obj[0])
FIFTYONE_LOCKED(class::getValueAsString, swig_obj[0])
FIFTYONE_LOCKED(class::getValues, swig_obj[0])
FIFTYONE_LOCKED(class::copyValueAsUTF8String, swig_obj[0])
FIFTYONE_LOCKED(class::getTargetIpAddress, swig_obj[0])
FIFTYONE_LOCKED(class::getValueAsIpAddress, swig_obj[0])
FIFTYONE_LOCKED(class::getValueAsUTF8String, swig_obj[0])
FIFTYONE_LOCKED(class::getValuesAsWeightedBoolList, swig_obj[0])
FIFTYONE_LOCKED(class::getValuesAsWeightedDoubleList, swig_obj[0])
FIFTYONE_LOCKED(class::getValuesAsWeightedIntegerList, swig_obj[0])
FIFTYONE_LOCKED(class::getValuesAsWeightedStringList, swig_obj[0])
FIFTYONE_LOCKED(class::getValuesAsWeightedUTF8StringList, swig_obj[0])
FIFTYONE_LOCKED(class::getValuesAsWeightedWKTStringList, swig_obj[0])
%enddef
FIFTYONE_LOCKED_RESULTS(ResultsBase)
FIFTYONE_LOCKED_RESULTS(ResultsIpi)
