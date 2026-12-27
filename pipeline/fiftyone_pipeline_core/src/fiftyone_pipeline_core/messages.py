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

 # Messages which may be reused for various property exceptions.

class Messages():

    # Property does not start with SetHeader. This takes the name of a property
    # as a format argument.

    PROPERTY_NOT_SET_HEADER = "Property Name '{}' does not start with 'SetHeader'."

    # Property Name is not in the valid format. This takes the property name 
    # as format argument.

    WRONG_PROPERTY_FORMAT = \
        "Property Name '{}' is not in the expected format i.e. SetHeader[Identifier][HeaderName]. "
    
    # Element not found in flowData. This takes the element datakey 
    # as format argument.
    ELEMENT_NOT_FOUND = \
        "Element '{}' is not present in the FlowData. "

    # Property not found in flowData. This takes the element datakey
    # and property names as format arguments.
    PROPERTY_NOT_FOUND = \
        "Property '{}' is not present in the FlowData against '{}' ElementData. "

    # FlowData already processed.
    FLOW_DATA_PROCESSED = "FlowData already processed"

    # A write to a FlowData that has finished processing. This takes what was
    # being added as a format argument.
    FLOW_DATA_FINISHED = (
        "This FlowData has finished processing, so {} cannot be added to it. "
        "A FlowData is read only once processing has finished.")

    # A write to ElementData once its FlowElement has finished. This takes
    # the name written and the element's data key as format arguments.
    ELEMENT_DATA_FINISHED = (
        "'{}' cannot be written to the '{}' ElementData, because the "
        "FlowElement that writes it has finished processing. ElementData is "
        "written only while the FlowElement that provides it processes.")

    # A value set in ElementData that the FlowElement now processing neither
    # provides nor shares. This takes the data key as a format argument.
    ELEMENT_DATA_NOT_SHARED = (
        "Element data under key '{}' cannot be written, because the element "
        "now processing neither provides nor shares it.")

    # A read of ElementData whose FlowData has been closed, once the data
    # has gone back to its FlowElement's pool. This takes the key read and
    # the element's data key as format arguments.
    ELEMENT_DATA_CLOSED = (
        "'{}' cannot be read from the '{}' ElementData, because its "
        "FlowData has been closed. Read the values needed before closing "
        "the FlowData.")

    # The evidence a Flow Element accepts could not be read for a client-side
    # response. This takes the data keys of the elements as a format argument.
    CLIENT_SIDE_FILTER_NOT_READ = (
        "The evidence accepted by {} could not be read, so the client-side "
        "response has no ETag and is not cached.")

    # The usage sharing element is not the last Flow Element. This takes the
    # element's class name, its position counting from 1 and the number of
    # Flow Elements as format arguments.
    USAGE_SHARING_NOT_LAST = (
        "The usage sharing element must be the last Flow Element and "
        "outside any parallel group. {} is Flow Element {} of {} in this "
        "Pipeline.")

    # A Flow Element writes the data of one that gives an instance of its
    # data to more than one request, as an engine with a results cache
    # does. This takes the class name and data key of each, the one with
    # the cache first, as format arguments.
    SHARED_DATA_REUSED = (
        "{} with data key '{}' cannot have a cache that gives one instance "
        "of its data to more than one request, because {} with data key "
        "'{}' writes that data in the same Pipeline. Remove the cache, or "
        "use one that gives each request a copy of its own.")

    # A Flow Element writes the data of one that takes a cache through
    # set_cache and does not say it refuses one given once the Pipeline is
    # built. This takes the class name and data key of each, the one taking
    # the cache first, as format arguments.
    SHARED_DATA_CACHE_NOT_REFUSED = (
        "{} with data key '{}' cannot be in a Pipeline where {} with data "
        "key '{}' writes its data, because it takes a cache with set_cache "
        "and does not say it refuses a cache given once the Pipeline is "
        "built. Use an engine that refuses such a cache, as an Engine of "
        "fiftyone_pipeline_engines 4.6.3 or later does.")
