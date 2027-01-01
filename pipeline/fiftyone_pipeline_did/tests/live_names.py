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

"""The live 51Did tests look for the cloud's name again when it isn't found.

A macOS runner loses the name now and then, and every request fails at once
until it's back. live_cloud.py does this for the tests that use the Cloud
Request Engine. These tests use DidClient and urllib, which both find a host
through socket.getaddrinfo.
"""

import socket
import time
from unittest import mock

import pytest

from .live_cloud import NAME_ATTEMPTS, NAME_PAUSE_SECONDS


def looked_up_again(getaddrinfo, sleep=time.sleep):
    """The getaddrinfo given, asked again while it finds no name, as often as
    live_cloud.py does."""
    def patient(*args, **kwargs):
        for _ in range(NAME_ATTEMPTS - 1):
            try:
                return getaddrinfo(*args, **kwargs)
            except socket.gaierror:
                sleep(NAME_PAUSE_SECONDS)
        return getaddrinfo(*args, **kwargs)
    return patient


def patient_lookup():
    """Gives every request from here on time for the name to come back, until
    the patch is stopped."""
    return mock.patch.object(
        socket, "getaddrinfo", looked_up_again(socket.getaddrinfo))


@pytest.fixture(scope="module", autouse=True)
def live_names():
    """Used by every test of a module that imports it."""
    with patient_lookup():
        yield
