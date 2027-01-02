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
FIFTYONE_LOCKED(EngineDeviceDetection::processDeviceDetection, swig_obj[1])
FIFTYONE_LOCKED(EngineHash::process, swig_obj[1])
FIFTYONE_LOCKED(EngineHash::processBase, swig_obj[1])
FIFTYONE_LOCKED(EngineHash::processDeviceDetection, swig_obj[1])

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
%pythonprepend std::vector::iterator %{
        self = self[:]
%}

/* A call that reads a vector passed to it copies that vector first, by
 * its locked slice, so another thread changing it cannot reach the
 * call, and a vector assigned into itself reads its old items. */
%pythonprepend std::vector::__setitem__ %{
        args = tuple(a[:] if isinstance(a, type(self)) else a
                     for a in args)
%}
%pythonprepend std::vector::__setslice__ %{
        args = tuple(a[:] if isinstance(a, type(self)) else a
                     for a in args)
%}
%pythonprepend RequiredPropertiesConfig::RequiredPropertiesConfig %{
        args = tuple(a[:] if isinstance(a, VectorStringSwig) else a
                     for a in args)
%}
%pythonprepend ConfigBase::setTempDirectories %{
        if isinstance(tempDirs, VectorStringSwig):
            tempDirs = tempDirs[:]
%}
%pythonprepend ConfigHash::setIndexedProperties %{
        if isinstance(names, VectorStringSwig):
            names = names[:]
%}

/* A vector made with a size the library cannot hold raises an error. */
%exception std::vector::vector {
	try {
		$action;
	}
	FIFTYONE_STANDARD_CATCHES
}

/* A configuration's temporary directories, and a hash configuration's
 * indexed properties, are vectors, so setting them while another
 * thread reads them freed memory the reader used. These calls lock the
 * configuration. */
FIFTYONE_LOCKED(ConfigBase::setTempDirectories, swig_obj[0])
FIFTYONE_LOCKED(ConfigBase::getTempDirectories, swig_obj[0])
FIFTYONE_LOCKED(ConfigHash::setIndexedProperties, swig_obj[0])
FIFTYONE_LOCKED(ConfigHash::getIndexedProperties, swig_obj[0])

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
FIFTYONE_LOCKED(ConfigDeviceDetection::getAllowUnmatched, swig_obj[0])
FIFTYONE_LOCKED(ConfigDeviceDetection::getMaxMatchedUserAgentLength, swig_obj[0])
FIFTYONE_LOCKED(ConfigDeviceDetection::getUpdateMatchedUserAgent, swig_obj[0])
FIFTYONE_LOCKED(ConfigDeviceDetection::setAllowUnmatched, swig_obj[0])
FIFTYONE_LOCKED(ConfigDeviceDetection::setMaxMatchedUserAgentLength, swig_obj[0])
FIFTYONE_LOCKED(ConfigDeviceDetection::setUpdateMatchedUserAgent, swig_obj[0])
FIFTYONE_LOCKED(ConfigHash::getConcurrency, swig_obj[0])
FIFTYONE_LOCKED(ConfigHash::getDifference, swig_obj[0])
FIFTYONE_LOCKED(ConfigHash::getDrift, swig_obj[0])
FIFTYONE_LOCKED(ConfigHash::getNodes, swig_obj[0])
FIFTYONE_LOCKED(ConfigHash::getProfileOffsets, swig_obj[0])
FIFTYONE_LOCKED(ConfigHash::getProfiles, swig_obj[0])
FIFTYONE_LOCKED(ConfigHash::getProperties, swig_obj[0])
FIFTYONE_LOCKED(ConfigHash::getPropertyValueIndex, swig_obj[0])
FIFTYONE_LOCKED(ConfigHash::getStrings, swig_obj[0])
FIFTYONE_LOCKED(ConfigHash::getTraceRoute, swig_obj[0])
FIFTYONE_LOCKED(ConfigHash::getUsePerformanceGraph, swig_obj[0])
FIFTYONE_LOCKED(ConfigHash::getUsePredictiveGraph, swig_obj[0])
FIFTYONE_LOCKED(ConfigHash::getValues, swig_obj[0])
FIFTYONE_LOCKED(ConfigHash::setBalanced, swig_obj[0])
FIFTYONE_LOCKED(ConfigHash::setBalancedTemp, swig_obj[0])
FIFTYONE_LOCKED(ConfigHash::setConcurrency, swig_obj[0])
FIFTYONE_LOCKED(ConfigHash::setDifference, swig_obj[0])
FIFTYONE_LOCKED(ConfigHash::setDrift, swig_obj[0])
FIFTYONE_LOCKED(ConfigHash::setHighPerformance, swig_obj[0])
FIFTYONE_LOCKED(ConfigHash::setLowMemory, swig_obj[0])
FIFTYONE_LOCKED(ConfigHash::setMaxPerformance, swig_obj[0])
FIFTYONE_LOCKED(ConfigHash::setPropertyValueIndex, swig_obj[0])
FIFTYONE_LOCKED(ConfigHash::setTraceRoute, swig_obj[0])
FIFTYONE_LOCKED(ConfigHash::setUsePerformanceGraph, swig_obj[0])
FIFTYONE_LOCKED(ConfigHash::setUsePredictiveGraph, swig_obj[0])

/* An engine's licence key and update URL are strings that its setters
 * replace, so the calls that set or read them lock the engine. */
FIFTYONE_LOCKED(EngineBase::setLicenseKey, swig_obj[0])
FIFTYONE_LOCKED(EngineBase::setDataUpdateUrl, swig_obj[0])
FIFTYONE_LOCKED(EngineBase::getDataUpdateUrl, swig_obj[0])
FIFTYONE_LOCKED(EngineBase::getAutomaticUpdatesEnabled, swig_obj[0])

/* The default element data key is one string shared by the class, so
 * setting and reading it hold one mutex. Nothing else reads it. */
%{
#include <mutex>
static std::mutex fiftyoneDefaultKeyMutex;
%}
%typemap(varin) std::string defaultElementDataKey {
	std::string *ptr = (std::string *)0;
	int res = SWIG_AsPtr_std_string($input, &ptr);
	if (!SWIG_IsOK(res) || !ptr) {
		SWIG_exception_fail(SWIG_ArgError((ptr ? res : SWIG_TypeError)),
			"in variable 'defaultElementDataKey'");
	}
	{
		std::lock_guard<std::mutex> fiftyoneKeyGuard(
			fiftyoneDefaultKeyMutex);
		$1 = *ptr;
	}
	if (SWIG_IsNewObj(res)) delete ptr;
}
%typemap(varout) std::string defaultElementDataKey {
	std::string fiftyoneKeyCopy;
	{
		std::lock_guard<std::mutex> fiftyoneKeyGuard(
			fiftyoneDefaultKeyMutex);
		fiftyoneKeyCopy = $1;
	}
	$result = SWIG_From_std_string(fiftyoneKeyCopy);
}

/* A transform keeps one buffer that each of its calls resizes and
 * writes, so each call locks the transform. Making one with a capacity
 * the library cannot hold raises an error. */
FIFTYONE_LOCKED(Transform::fromJsonGHEV, swig_obj[0])
FIFTYONE_LOCKED(Transform::fromBase64GHEV, swig_obj[0])
FIFTYONE_LOCKED(Transform::fromSUA, swig_obj[0])
%exception Transform::Transform {
	try {
		$action;
	}
	FIFTYONE_STANDARD_CATCHES
}

/* A results serializer also keeps one buffer that each call may grow,
 * so the call locks the serializer, and making one with a size the
 * library cannot hold raises an error. */
FIFTYONE_LOCKED(ResultsHashSerializer::allValuesJson, swig_obj[0])
%exception ResultsHashSerializer::ResultsHashSerializer {
	try {
		$action;
	}
	FIFTYONE_STANDARD_CATCHES
}

/* An engine copies its configuration while it is made, so making one
 * locks the configuration, as its setters and getters do. */
FIFTYONE_LOCKED(EngineHash::EngineHash, swig_obj[1])

/* A hash configuration's collection settings point into the
 * configuration, so each keeps the Python object of the configuration
 * it came from, which then outlives it. */
%pythonappend ConfigHash::getStrings %{
        if val is not None:
            val._fiftyone_owner = self
%}
%pythonappend ConfigHash::getProperties %{
        if val is not None:
            val._fiftyone_owner = self
%}
%pythonappend ConfigHash::getValues %{
        if val is not None:
            val._fiftyone_owner = self
%}
%pythonappend ConfigHash::getProfiles %{
        if val is not None:
            val._fiftyone_owner = self
%}
%pythonappend ConfigHash::getNodes %{
        if val is not None:
            val._fiftyone_owner = self
%}
%pythonappend ConfigHash::getProfileOffsets %{
        if val is not None:
            val._fiftyone_owner = self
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
FIFTYONE_LOCKED(class::getDeviceId, swig_obj[0])
FIFTYONE_LOCKED(class::getDifference, swig_obj[0])
FIFTYONE_LOCKED(class::getDrift, swig_obj[0])
FIFTYONE_LOCKED(class::getIterations, swig_obj[0])
FIFTYONE_LOCKED(class::getMatchedNodes, swig_obj[0])
FIFTYONE_LOCKED(class::getMethod, swig_obj[0])
FIFTYONE_LOCKED(class::getTrace, swig_obj[0])
FIFTYONE_LOCKED(class::getUserAgent, swig_obj[0])
FIFTYONE_LOCKED(class::getUserAgents, swig_obj[0])
%enddef
FIFTYONE_LOCKED_RESULTS(ResultsBase)
FIFTYONE_LOCKED_RESULTS(ResultsDeviceDetection)
FIFTYONE_LOCKED_RESULTS(ResultsHash)
