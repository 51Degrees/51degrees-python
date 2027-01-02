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

"""What every test of the package shares."""

import threading

import pytest


@pytest.fixture(autouse=True)
def _the_log_of_this_test_alone(caplog):
    """
    Keep what an earlier test's thread logs out of this test's log. A fetch
    that a test leaves held ends after HOLD_LIMIT_SECONDS of stub_http, and
    the element warns of it then. What the shared timer's thread logs is left
    out too, once an earlier test has started it.
    """
    earlier = set(threading.enumerate()) - {threading.current_thread()}

    def is_of_this_test(_record):
        return threading.current_thread() not in earlier

    caplog.handler.addFilter(is_of_this_test)
    yield
    caplog.handler.removeFilter(is_of_this_test)
