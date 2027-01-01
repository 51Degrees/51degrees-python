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

"""
setup.py file for SWIG
"""
import sys
import platform
from setuptools import setup, Extension
from setuptools.command import develop
from setuptools.command.build_clib import build_clib
from distutils import sysconfig
from Cython.Distutils import build_ext
from glob import glob
import os
import io
import re
import shutil

# Read a text file and return the content as a string.
def read(file_name):

    """Read a text file and return the content as a string."""
    try:
        with io.open(
            os.path.join(os.path.dirname(__file__), file_name), encoding="utf-8"
        ) as f:
            return f.read().strip()
    except:
        return "0.0.0"

def get_version():

    version = None

    # Try to get the correct version from platform.
    is_64bits = sys.maxsize > 2**32
    if is_64bits:
        if 'Windows' in platform.system():
            version = "win_64_"
        if 'Linux' in platform.system():
            version = "linux_64_"
        if 'Darwin' in platform.system():
            version = "darwin_64_"
    else:
        if 'Windows' in platform.system():
            version = "win_32_"
        if 'Linux' in platform.system():
            version = "linux_32_"
        if 'Darwin' in platform.system():
            # No 32 bit python on Mac
            version = None
            raise Exception("Sorry, No 32 bit Python on Mac")

    python_version = str(sys.version_info[0])
    return version + python_version

def remove_inherited_warning_options(compiler):

    """Take the warning options the compiler is given before ours out of its
    command lines, so the warning options below are the only ones. setuptools
    gives MSVC /W3, and cl warns (D9025) when /W4 overrides it, which /WX does
    not make an error. Python's own build flags can give GCC and Clang a
    -Wno-<name> that turns a warning off, such as -Wno-unused-result."""
    if compiler.compiler_type == "msvc":
        if not compiler.initialized:
            compiler.initialize()
        for options in (compiler.compile_options,
                        compiler.compile_options_debug):
            options[:] = [o for o in options if not re.fullmatch(r"/W\d", o)]
        return
    for name in getattr(compiler, "executables", {}):
        command = getattr(compiler, name, None)
        if isinstance(command, list):
            command[:] = [o for o in command if not o.startswith("-Wno-")]

def warnings_are_errors():

    """True when the environment variable _51DEGREES_WARNINGS_AS_ERRORS is
    "true", ignoring case, as the builds 51Degrees runs set it. Every compiler
    warning then stops the build. An install from source elsewhere leaves it
    unset, so a new warning is shown and the install goes on."""
    return os.environ.get(
        "_51DEGREES_WARNINGS_AS_ERRORS", "").lower() == "true"

class LibraryBuilder(build_clib):
    def build_libraries(self, libraries):
        remove_inherited_warning_options(self.compiler)
        super().build_libraries(libraries)

class NoSuffixBuilder(build_ext):
    def build_extensions(self):
        remove_inherited_warning_options(self.compiler)
        super().build_extensions()

    def get_ext_filename(self, ext_name):
        filename = super().get_ext_filename(ext_name)
        suffix = sysconfig.get_config_var('EXT_SUFFIX')
        if suffix is None:
            suffix = sysconfig.get_config_var('SO')

        print("**" + filename + "**\r\n")
        print("**" + suffix + "**\r\n")

        # Get the version from the suffix.
        version = get_version()

        ext = os.path.splitext(filename)[1]

        if self.inplace:
            return "./" + filename.replace(suffix, "") + ext
        else:
            return filename.replace(suffix, "") + ext

# IP intelligence data files are large so 64 bit file offsets must be
# used when reading them. All the native libraries (wrapper, C++ and C)
# must be compiled with the same setting.
#
# FIFTYONE_DEGREES_REDUCED_FILE must also be defined to match the cxx
# CMake build (option ReducedFile, ON by default). It changes on-disk
# struct layouts (see common-cxx profile.h / value.h) for the reduced
# data file format used by 4.5 and later data files. The .NET and Java
# bindings build the cxx via CMake and so inherit this define; the Python
# build must set it explicitly or it reads the data file with the wrong
# struct layout (empty results and crashes). All three native libraries
# (wrapper, C++ and C) must be compiled with the same setting.

def stage_native_source():

    """Copy the native source this engine is built from into the package.

    The source is kept once, in the cxx submodule at the root of
    51degrees-python (51degrees-cxx), and a package can only build and ship
    files inside its own folder, so the parts it needs are copied here and the
    source distribution carries them. Building from a source distribution has
    the copy already and no cxx folder above it, so nothing is copied then."""

    here = os.path.dirname(os.path.abspath(__file__))
    source = os.path.join(here, "..", "..", "cxx", "src")
    dest = os.path.join(here, "src", "fiftyone_ipintelligence_onpremise", "cxx", "src")
    if os.path.isdir(source) == False:
        if os.path.isdir(dest) == False:
            raise RuntimeError(
                "No native source: check out the cxx submodule at the root "
                "of 51degrees-python (git submodule update --init cxx).")
        return
    # IP Intelligence needs common and its own folder only. Each package compiles
    # its own copy of common, because IP Intelligence builds it with settings
    # that change structure sizes.
    for folder in ('common', 'ipi'):
        target = os.path.join(dest, folder)
        shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(os.path.join(source, folder), target)


stage_native_source()

# SWIGPYTHON_NOGIL makes the native module declare that it runs without the
# global interpreter lock on free-threaded builds of Python. Every native
# object a call changes is locked for that call (see free_threading.i).
define_macros = [
    ('FIFTYONE_DEGREES_LARGE_DATA_FILE_SUPPORT', '1'),
    ('FIFTYONE_DEGREES_REDUCED_FILE', '1'),
    ('SWIGPYTHON_NOGIL', None)]
extra_compile_args = [
    '-DFIFTYONE_DEGREES_LARGE_DATA_FILE_SUPPORT=1',
    '-DFIFTYONE_DEGREES_REDUCED_FILE=1']
extra_link_args = []
# Extra compilation flags for C library
cflags = [
    '-DFIFTYONE_DEGREES_LARGE_DATA_FILE_SUPPORT=1',
    '-DFIFTYONE_DEGREES_REDUCED_FILE=1']

# The warnings of -Wall -Wextra and /W4 are on for the wrapper, the C++ and
# the C alike, and are errors when warnings_are_errors() says so.
if sys.platform != "win32":
    extra_compile_args.extend([
        '-fPIC',
        '-std=gnu++17',
        '-Wall',
        '-Wextra',
        '-D_FILE_OFFSET_BITS=64'
    ])
    cflags.extend([
        '-std=gnu11',
        '-Wall',
        '-Wextra',
        '-D_FILE_OFFSET_BITS=64'
    ])
    if warnings_are_errors():
        extra_compile_args.append('-Werror')
        cflags.append('-Werror')


if sys.platform == "win32":
    extra_compile_args.extend([
        '/std:c++17',
        '/D_UNICODE',
        '/DUNICODE',
        '/W4'
    ])
    cflags.extend([
        '/D_UNICODE',
        '/DUNICODE',
        '/W4'
    ])
    if warnings_are_errors():
        extra_compile_args.append('/WX')
        cflags.append('/WX')
        extra_link_args.append('/WX')

if sys.platform == "linux":
    extra_link_args.extend([
        '-latomic'
    ])

if sys.platform == 'darwin':
    # This is flaged in CPython
    extra_compile_args.extend([
        '-DGCC_ENABLE_CPP_EXCEPTIONS=YES'
    ])

IpIntelligenceEngineModule = Extension('_IpIntelligenceEngineModule',
        sources=[
        # Python Wrapper
        # "fiftyone_ipintelligence_onpremise/ipi_python.i"
        "src/fiftyone_ipintelligence_onpremise/ipi_python_wrap.cxx"
        ],
        define_macros=define_macros,
        extra_compile_args=extra_compile_args,
        extra_link_args=extra_link_args,
        language='c++',
    )

cpplib = ('cpplib', {
        'sources': [
            # Common C++
            *glob("src/fiftyone_ipintelligence_onpremise/cxx/src/common/*.cpp"),
            # IP Intelligence C++
            *glob("src/fiftyone_ipintelligence_onpremise/cxx/src/ipi/*.cpp"),
            ],
        'cflags': extra_compile_args
    })

clib = ('clib', {
        'sources': [
            # Common C
            *glob("src/fiftyone_ipintelligence_onpremise/cxx/src/common/*.c"),
            # IP Intelligence C
            *glob("src/fiftyone_ipintelligence_onpremise/cxx/src/ipi/*.c"),
            # IP Graph C
            *glob("src/fiftyone_ipintelligence_onpremise/cxx/src/ipi/graph/*.c"),
        ],
        'cflags': cflags
    })

setup(
    cmdclass={"build_ext": NoSuffixBuilder, "build_clib": LibraryBuilder},
    name="fiftyone_ipintelligence_onpremise",
    version=read("version.txt"),
    author="51Degrees Engineering",
    author_email="engineering@51degrees.com",
    project_urls={
        "Homepage": "https://51degrees.com/ip-intelligence?utm_source=pypi&utm_medium=package&utm_campaign=51degrees-python&utm_content=fiftyone_ipintelligence_onpremise&utm_term=homepage",
        "Documentation": "https://51degrees.com/documentation/_ip_intelligence__index.html?utm_source=pypi&utm_medium=package&utm_campaign=51degrees-python&utm_content=fiftyone_ipintelligence_onpremise&utm_term=documentation",
        "Source": "https://github.com/51Degrees/51degrees-python",
    },
    description = """IP Intelligence and IP geolocation for Python that finds an IP address's likely location (country, region, town, and coordinates), connection type, and network by reading a data file on your server. An alternative to MaxMind, IP2Location, IPinfo, DB-IP and Digital Element.""",
    keywords=[
        "51degrees",
        "ip-intelligence",
        "ip-geolocation",
        "geoip",
        "ip-lookup",
        "asn",
        "ip-to-country",
        "maxmind",
        "ipinfo",
        "ip2location",
        "db-ip",
        "digital-element"
    ],
    long_description=read("readme.md"),
    long_description_content_type="text/markdown",
    python_requires=">=3.10",
    license="EUPL-1.2",
    libraries=[cpplib, clib],
    ext_package="fiftyone_ipintelligence_onpremise",
    ext_modules=[IpIntelligenceEngineModule],
    py_modules=["fiftyone_ipintelligence_onpremise"],
    packages=["fiftyone_ipintelligence_onpremise"],
    package_dir={"": "src"},
    install_requires=[
        "fiftyone_ipintelligence_shared",
        "fiftyone_pipeline_engines_fiftyone",
        # The first version with ElementDataPool, which the engine of this
        # package keeps its Element Data in for reuse.
        "fiftyone_pipeline_core>=4.5.44",
        # The first version whose data file update service asks a data file
        # for get_published_date.
        "fiftyone_pipeline_engines>=4.6.3",
    ],
)
