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

/* The wrapper is built with the warnings of -Wall -Wextra and /W4 as errors,
 * so SWIG is asked to leave on the warnings it turns off for the whole wrapper
 * (C4505 and the C runtime deprecation warnings). SWIG's runtime defines
 * helper functions that a module may not call. GCC and Clang are told so by
 * SWIG's unused attribute, which MSVC has no equivalent for, so on MSVC they
 * are inline, as unused inline functions are expected. Only the arguments
 * that differ are checked to tell the overloads apart (fast dispatch), which
 * also keeps each check in a scope of its own so no local hides another.
 *
 * SWIG still writes these pragmas in the wrapper, and no SWIG setting
 * removes them. None of them changes this build:
 * - GCC "-Wregister", around Python.h only, for Python 2.7 headers. The
 *   Python headers this package builds with use register only for GNU
 *   explicit register variables, which -Wregister does not report.
 * - Intel compiler warning 592, for the Intel compiler only.
 * - GCC "-Wdeprecated" and "-Wdeprecated-declarations", and MSVC 4996,
 *   around PyObject_AsReadBuffer, only when SWIG_PYTHON_OLD_BUFFER_PROTOCOL
 *   is defined. This build does not define it.
 * ci/native-warnings.Tests.ps1 fails on any other pragma in the wrapper. */
%begin %{
#define SWIG_MSC_UNSUPPRESS_4505
#define SWIG_NO_CRT_SECURE_NO_DEPRECATE
#define SWIG_NO_SCL_SECURE_NO_DEPRECATE
#if defined(_MSC_VER)
#define SWIGINTERN static inline
#define SWIGINTERNINLINE static inline
#define SWIGRUNTIMEINLINE static inline
#endif
%}
%feature("fastdispatch");

%include <pybuffer.i>

/* Data given in memory is read through the buffer protocol, and the buffer
 * is held until the call returns, as the native code reads it without the
 * global interpreter lock. While it is held, a bytearray cannot be resized,
 * so another thread that tries gets BufferError rather than freeing the
 * memory being read. */
%{
/* A buffer taken from a Python object, released after the call. */
struct HeldBuffer {
	Py_buffer view;
	bool held = false;
};
%}
%typemap(in) (unsigned char data[], long length) (HeldBuffer buffer) {
	if (PyObject_GetBuffer($input, &buffer.view, PyBUF_CONTIG_RO) != 0) {
		PyErr_Clear();
		%argument_fail(SWIG_TypeError, "(unsigned char data[], long length)",
			$symname, $argnum);
	}
	buffer.held = true;
	$1 = (unsigned char *)buffer.view.buf;
	$2 = (long)buffer.view.len;
}
%typemap(freearg) (unsigned char data[], long length) {
	if (buffer$argnum.held) {
		PyBuffer_Release(&buffer$argnum.view);
		buffer$argnum.held = false;
	}
}
%rename(refreshDataFromFile) refreshData(const char *fileName);
%rename(refreshDataFromMemory) refreshData(unsigned char data[], long length);

/* The engine lets go of the Python global interpreter lock while the native
 * code loads a data file, processes evidence or refreshes its data, so other
 * threads run Python meanwhile, and threads process evidence in parallel
 * with one engine. The native engine is safe to share between threads. A
 * results object and an evidence object are not, and each Flow Data has its
 * own. The arguments are converted before the lock is let go, and the
 * results are wrapped after it is taken back, so no Python API is called
 * without it. Data given in memory is copied by the native code while the
 * lock is let go, so the caller must not change it until the call returns.
 *
 * Refreshes still run one at a time, so that only one new copy of the data
 * is loaded at once beside the one in use. */
%{
#include <mutex>

/* Held for each refresh, so that two never run at once. */
static std::mutex oneRefreshAtATime;

/* Calls call without the global interpreter lock, and takes the lock back
 * before an error from the call is raised in Python. */
template <typename Call>
static void withoutGil(Call call) {
	PyThreadState *state = PyEval_SaveThread();
	try {
		call();
	}
	catch (...) {
		PyEval_RestoreThread(state);
		throw;
	}
	PyEval_RestoreThread(state);
}

/* Calls refresh without the global interpreter lock, one refresh at a time.
 * The refresh lock is taken without the global interpreter lock, so a thread
 * waiting for it never stops other threads running Python. */
template <typename Refresh>
static void refreshWithoutGil(Refresh refresh) {
	withoutGil([&]() {
		std::lock_guard<std::mutex> lock(oneRefreshAtATime);
		refresh();
	});
}
%}

%feature("action") EngineHash(
	const std::string &fileName,
	ConfigHash *config,
	RequiredPropertiesConfig *properties) %{
	withoutGil([&]() {
		result = ((EngineHash *)new EngineHash(
			(std::string const &)*arg1, arg2, arg3));
	});
%}
%feature("action") EngineHash(
	unsigned char data[],
	long length,
	ConfigHash *config,
	RequiredPropertiesConfig *properties) %{
	withoutGil([&]() {
		result = ((EngineHash *)new EngineHash(arg1, arg2, arg3, arg4));
	});
%}
%feature("action") process(EvidenceDeviceDetection *evidence) %{
	withoutGil([&]() { result = (ResultsHash *)arg1->process(arg2); });
%}
%feature("action") process(const char *userAgent) %{
	withoutGil([&]() {
		result = (ResultsHash *)arg1->process((char const *)arg2);
	});
%}
%feature("action") processDeviceDetection(EvidenceDeviceDetection *evidence) %{
	withoutGil([&]() {
		result = (ResultsDeviceDetection *)arg1->processDeviceDetection(arg2);
	});
%}
%feature("action") processDeviceDetection(const char *userAgent) %{
	withoutGil([&]() {
		result = (ResultsDeviceDetection *)arg1->processDeviceDetection(
			(char const *)arg2);
	});
%}
%feature("action") processBase(EvidenceBase *evidence) %{
	withoutGil([&]() { result = (ResultsBase *)arg1->processBase(arg2); });
%}
%feature("action") refreshData() %{
	refreshWithoutGil([&]() { arg1->refreshData(); });
%}
%feature("action") refreshData(const char *fileName) %{
	refreshWithoutGil([&]() { arg1->refreshData((char const *)arg2); });
%}
%feature("action") refreshData(unsigned char data[], long length) %{
	refreshWithoutGil([&]() { arg1->refreshData(arg2, arg3); });
%}

%include "cxx/src/dd/hash/hash.i"