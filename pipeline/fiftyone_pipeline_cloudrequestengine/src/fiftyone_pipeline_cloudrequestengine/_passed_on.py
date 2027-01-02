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

"""
What this package leaves out of the evidence it passes on, whichever element
accepts it. The rules are those of the core package. They are written out here
as well, so the package still works beside an older fiftyone_pipeline_core.
"""

import re

try:
    from fiftyone_pipeline_core.passed_on import is_passed_on, passed_on_value
except ImportError:
    _NEVER_PASSED_ON = frozenset((
        "query.signature", "query.signature-input", "query.signature-agent",
        "query.host", "query.protocol", "query.request-method",
        "query.request-path", "query.request-query"))
    _CREDENTIAL_NAMES = ("authorization", "proxy-authorization")
    _REFERER_NAME = "referer"

    def _is_named(key, name):
        return key == name or key.endswith("." + name)

    def is_passed_on(key):
        key = str(key).lower()
        return key not in _NEVER_PASSED_ON and \
            not any(_is_named(key, name) for name in _CREDENTIAL_NAMES)

    def passed_on_value(key, value):
        if value is None or not _is_named(str(key).lower(), _REFERER_NAME):
            return value
        if isinstance(value, bytes):
            return re.split(b"[?#]", value, maxsplit=1)[0]
        page, *rest = re.split("[?#]", str(value), maxsplit=1)
        return page if rest else value
