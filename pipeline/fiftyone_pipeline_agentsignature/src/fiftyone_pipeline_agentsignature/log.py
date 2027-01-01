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
The guard every log line of the element is written under, and how the trace
of an error is written in one.
"""

import contextlib
import traceback

# Drops an Exception a logger, or a handler of it, raises while a line is
# written, so a line that cannot be written leaves a request its answer, a
# pipeline built, and a thread running. Anything else, such as SystemExit, is
# not dropped here. It holds no state, so every thread shares it.
LOG_GUARD = contextlib.suppress(Exception)


def trace_of(error):
    """!
    The trace of an error, and of those that led to it, as a log entry
    carries it. It gives where each was raised and its type.

    @type error: BaseException
    @rtype: str
    """
    parts = []
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        parts.append("".join(traceback.format_tb(error.__traceback__)) +
                     type_of(error))
        error = error.__cause__ or (
            None if error.__suppress_context__ else error.__context__)
    return "\nwhich came after\n".join(parts)


def type_of(error):
    """!
    The name of the type of an error, with that of the error it gives as its
    reason, such as the one a URLError holds.

    @type error: BaseException
    @rtype: str
    """
    name = type(error).__name__
    reason = getattr(error, "reason", None)
    return name + " from " + type(reason).__name__ \
        if isinstance(reason, BaseException) else name
