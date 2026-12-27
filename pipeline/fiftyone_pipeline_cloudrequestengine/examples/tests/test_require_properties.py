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
Checks require_properties in helpers.py, which the mixed example tests call
before they run. These need no resource key.
"""

from unittest import mock

import pytest

import helpers

VALUES = ["device.ismobile", "ip.registeredname"]


def test_a_licence_key_is_not_checked():
    with mock.patch.object(helpers, "missing_from_key") as missing:
        helpers.require_properties({"license_key": "a licence"}, VALUES)
    missing.assert_not_called()


def test_a_resource_key_is_checked_for_each_product():
    with mock.patch.object(
            helpers, "missing_from_key", return_value=None) as missing:
        helpers.require_properties({"resource_key": "a key"}, VALUES)
    missing.assert_called_once_with(
        {"device": ["ismobile"], "ip": ["registeredname"]})


def test_a_resource_key_that_lacks_a_property_fails_without_a_traceback():
    with mock.patch.object(
            helpers, "missing_from_key", return_value="The key lacks it."), \
            pytest.raises(pytest.fail.Exception) as failed:
        helpers.require_properties({"resource_key": "a key"}, VALUES)
    assert str(failed.value) == "The key lacks it."
    assert failed.value.pytrace is False
