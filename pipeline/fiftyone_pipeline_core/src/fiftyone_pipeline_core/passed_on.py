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
The rules for passing evidence on that the Cloud Request Engine and usage
sharing have in common. See
https://github.com/51Degrees/specifications/blob/4f84037bbbeaa2253681e3f3c0b913b42c244755/pipeline-specification/pipeline-elements/usage-sharing-element.md#what-is-never-shared
"""

from .constants import Constants

CREDENTIAL_HEADERS = ("header.authorization", "header.proxy-authorization")
REFERER_HEADER = "header.referer"


def _is_named(key, name):
    return key == name or key.endswith("." + name)


def is_passed_on(key):
    """!
    Whether the Cloud Request Engine and usage sharing can pass on the
    evidence of a key. They never pass on the query keys in
    Constants.EVIDENCE_NEVER_PASSED_ON, or the Authorization and
    Proxy-Authorization headers, as the whole key or after a dot, whichever
    element accepts them. Each has more rules of its own.

    @type key: str
    @param key: The evidence key, in any letter case
    @rtype: bool
    @return: False if the evidence is left out
    """

    key = str(key).lower()
    return key not in Constants.EVIDENCE_NEVER_PASSED_ON and \
        not any(_is_named(key, name) for name in CREDENTIAL_HEADERS)


def passed_on_value(key, value):
    """!
    The value the Cloud Request Engine and usage sharing pass on for a key.
    A Referer header is passed on up to its first question mark, as the rest
    is the query string of another page. Any other value is unchanged.

    @type key: str
    @param key: The evidence key, in any letter case
    @type value: object
    @param value: The evidence value
    @return: The value to pass on
    """

    if value is None or not _is_named(str(key).lower(), REFERER_HEADER):
        return value
    if isinstance(value, bytes):
        return value.partition(b"?")[0]
    page, mark, _ = str(value).partition("?")
    return page if mark else value
