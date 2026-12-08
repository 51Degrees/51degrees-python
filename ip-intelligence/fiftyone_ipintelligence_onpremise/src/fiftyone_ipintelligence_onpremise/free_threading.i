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
 * map entries, and reading a value writes into the results. So these calls
 * lock the Python wrapper of the object they use, with a per-object critical
 * section, for the length of the call.
 * - Every process call locks the evidence it is given.
 * - Every call that changes the items of an evidence object, or of any other
 *   string map, locks that map. These are setting, deleting and erasing an
 *   item, clear, and swap. Swap locks only the map it is called on, not the
 *   map it is given.
 * - Every call that reads a results object locks it.
 * Reads of a map's items from Python, and its iterators, take no lock, so
 * code that changes an evidence object on one thread must not read it on
 * another at the same time. Calls on different objects never wait for each
 * other, and the engine itself is not locked, so lookups on different
 * evidence run at once. Builds of Python with the GIL need no lock, so there
 * it does nothing. */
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
FIFTYONE_LOCKED(%arg(std::map<std::string, std::string>::swap), swig_obj[0])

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
