# *********************************************************************
# This Original Work is copyright of 51 Degrees Mobile Experts Limited.
# Copyright 2027 51 Degrees Mobile Experts Limited, Davidson House,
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

IP_DESCRIPTION = ('The IPv4 address supplied as evidence, echoed back in '
                  'the results. Empty if no IPv4 address was in evidence.')
IPV6_DESCRIPTION = ('The IPv6 address supplied as evidence, echoed back in '
                    'the results. Empty if no IPv6 address was in evidence.')

CACHE_NOT_SUPPORTED = ('A results cache cannot be configured in the '
                       'on-premise IP intelligence engine. Its results '
                       'read from native memory, which is not safe to '
                       'share between requests.')

ENGINE_CLOSED = ('The on-premise IP intelligence engine has been closed, '
                 'so it cannot process evidence. Build a new pipeline.')

RESULTS_CLOSED = ('These IP intelligence results have been closed, so '
                  'their properties cannot be read. Read the values needed '
                  'before closing the FlowData.')

# The names that a pipeline builder passes on with the engine's own options.
# The engine doesn't use them, and it logs any other name it doesn't know.
PIPELINE_OPTIONS = frozenset((
    '__class__', 'add_javascript_builder',
    'add_javascript_builder_element', 'add_json_builder_element',
    'add_sequence_element', 'add_set_header_element', 'arguments',
    'auto_close_elements', 'data_file_update_service',
    'javascript_builder_settings', 'kwargs', 'resource_key',
    'settings', 'suppress_process_exceptions',
    'usage_sharing', 'use_setheader_properties'))

UNKNOWN_OPTION = ('The on-premise IP intelligence engine has no option named '
                  '{}, so it does nothing.')
