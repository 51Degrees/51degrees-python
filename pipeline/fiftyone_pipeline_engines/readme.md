# Pipeline Engines

![51Degrees](https://raw.githubusercontent.com/51Degrees/51degrees-python/main/.github/images/logo-160.png "Data rewards the curious") **Python Pipeline Engines**

[Developer Documentation](https://51degrees.com/documentation/_pipeline_api__concepts__pipeline_basics.html?utm_source=pypi&utm_medium=package&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_engines&utm_term=pipeline-engines "Developer Documentation")

## Introduction

The Pipeline is a generic web request intelligence and data processing solution with the ability to add a range of 51Degrees and/or custom plug ins (Engines) 

## Requirements

* Python 3.8+

## This package fiftyone_pipeline_engines

This package extends the `flow element` class created by the `fiftyone-pipeline-core` package into a specialized type of flow element called an engine. This allows for additional features including:

* An auto-updating data file for properties
* A service called when a requested property
* A caching system and implementation of an LRU (least recently used) cache

An engine's results cache gives the same instance of the engine's data to
every request with the same evidence. Where another element writes the
engine's data, by naming the engine's data key in its `shared_data_keys`,
the engine takes only a cache that stores a copy of each result and gives
each request a copy of its own, one whose `gives_copies` is `True`. Building
a pipeline with such an element raises a `ValueError` while the engine has
another cache, and so does giving the engine another cache, with `set_cache`
or by assigning `cache`, once it is in such a pipeline. The caches in this
package give the same instance, so their `gives_copies` is `False`. An
engine says it refuses such a cache with `refuses_later_cache`, and a
pipeline is not built where an element writes the data of an engine that
takes a cache with `set_cache` and does not say so. Another element writes
an engine's data where it shares, or has as its own data key, any key the
engine's data is held under, which `element_data_keys` gives. The Cloud
Request Engine holds its data under `cloud` and `cloud-response`. A pipeline
holds each element's data key and `shared_data_keys` as they are when it is
built, so a later change to them changes neither where its data is kept,
what it may write, nor these checks. An element may write a shared key only
where an element of the pipeline holds its data under it. Once an engine is
in a pipeline, it holds the cache it had then, its own or a class's, and
reads only that one. A cache given to the engine afterwards is checked and
held, `del engine.cache` leaves it with no cache, and a cache given to a
class does not reach it. An engine in no pipeline reads its cache as
before.

Engines created by 51Degrees:

- [**fiftyone_devicedetection**](https://pypi.org/project/fiftyone-devicedetection/) - Get details about the devices accessing your web page
- [**fiftyone_location**](https://pypi.org/project/fiftyone-location/) - Get postal address details from the location of devices accessing your web page

## Requirements 

* Python 3.8+
* The gitversion lib using `python -m pip install gitversion`

## Find out more

- [Build your own](https://51degrees.com/build-your-own?utm_source=pypi&utm_medium=package&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_engines&utm_term=find-out-more-build-your-own)
- [Pipeline API documentation](https://51degrees.com/documentation/_pipeline_api__concepts__pipeline_basics.html?utm_source=pypi&utm_medium=package&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_engines&utm_term=find-out-more-documentation)
- [Pipeline API examples](https://51degrees.com/documentation/_pipeline_api__examples__index.html?utm_source=pypi&utm_medium=package&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_engines&utm_term=find-out-more-examples)
- https://github.com/51Degrees/51degrees-python
