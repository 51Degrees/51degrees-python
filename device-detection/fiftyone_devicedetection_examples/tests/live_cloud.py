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

"""Where the tests that call the live 51Degrees cloud service find their
resource key, what they skip with when there is none, and what they
fail with when the key or the answer lacks what they asked for. Also how a test reads a setting from an
environment variable.

The same file is in each test folder whose tests read a setting from the
environment. A test with no key skips, naming the variable it reads,
and never fails for want of one. CI checks that the key is set before
it runs them, so a run that called nothing is not taken for a pass.
"""

import json
import os
import urllib.parse
import urllib.request

# The key that carries every property, which a test reads unless it names
# another.
RESOURCE_KEY_NAMES = ("_51DEGREES_RESOURCE_KEY_BESPOKE",)

# The name a person running an example sets. A test of an example gives the
# example its key under this name.
RESOURCE_KEY_VARIABLE = "_51DEGREES_RESOURCE_KEY"

ACCESSIBLE_PROPERTIES_URL = (
    "https://cloud.51degrees.com/api/v4/accessibleproperties?resource=<key>")

# The variable that names the cloud service, which the Cloud Request Engine
# and the 51Did client read too, and the cloud service when it is not set.
CLOUD_ENDPOINT_VARIABLE = "_51DEGREES_CLOUD_ENDPOINT"
DEFAULT_CLOUD_ENDPOINT = "https://cloud.51degrees.com/api/v4/"

CREATE_KEY_URL = "https://51degrees.com/configure?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=live_cloud.py&utm_term=resource-key-required"


def read_environment(name):
    """The value of the environment variable name, or None when it has
    none."""
    value = os.environ.get(name, "").strip()
    return value or None


def is_set(name):
    """Whether the environment variable name is set, whatever it holds,
    which is how a switch is read."""
    return name in os.environ


def find_resource_key(names=RESOURCE_KEY_NAMES):
    """The resource key set under the names, or None."""
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return None


def resource_key_variable(names=RESOURCE_KEY_NAMES):
    """The first of the names that holds a resource key, which is the one
    find_resource_key reads, or the first name when none does."""
    for name in names:
        if os.environ.get(name, "").strip():
            return name
    return names[0]


def lacks_property(property_name, product, names=RESOURCE_KEY_NAMES):
    """What to fail with when the resource key is set but does not include
    a property the test reads. product is the data key of the product the
    property is under, as in "device". property_name is a name, or a tuple
    of names any one of which would do. The message names the variable
    that holds the key, never the key."""
    if not isinstance(property_name, str):
        property_name = " or ".join(property_name)
    return (
        f"The resource key in {resource_key_variable(names)} does not "
        f"include the property {property_name} (product {product}), which "
        f"the test reads. To see the properties a key carries, open "
        f"{ACCESSIBLE_PROPERTIES_URL}. Create a key at {CREATE_KEY_URL}.")


def lacks_product(product, names=RESOURCE_KEY_NAMES):
    """What to fail with when the resource key is set but carries no
    property of the product the test reads, which is named by its data
    key."""
    return (
        f"The resource key in {resource_key_variable(names)} does not "
        f"include any property of the product {product}, which the test "
        f"reads. To see the properties a key carries, open "
        f"{ACCESSIBLE_PROPERTIES_URL}. Create a key at {CREATE_KEY_URL}.")


def cloud_endpoint():
    """The cloud service the tests call, ending with a slash."""
    endpoint = read_environment(CLOUD_ENDPOINT_VARIABLE) \
        or DEFAULT_CLOUD_ENDPOINT
    return endpoint if endpoint.endswith("/") else endpoint + "/"


# The seconds to wait for the cloud's list of a key's properties.
ACCESSIBLE_PROPERTIES_TIMEOUT = 10

# The lists of properties read so far, by endpoint and key.
_accessible = {}


def accessible_properties(endpoint, resource_key):
    """The properties the cloud service at endpoint says the resource key
    carries, as a set of lower case property names for each lower case
    product data key, or None when the answer could not be read. An answer
    that was read is kept, so the service is asked once for each key. One
    that could not be read is not kept, so the next test asks again."""
    if (endpoint, resource_key) in _accessible:
        return _accessible[(endpoint, resource_key)]
    url = (endpoint + "accessibleproperties?resource="
           + urllib.parse.quote(resource_key, safe=""))
    try:
        with urllib.request.urlopen(
                url, timeout=ACCESSIBLE_PROPERTIES_TIMEOUT) as response:
            answer = json.loads(response.read().decode("utf-8"))
        carried = {
            str(product).lower(): {
                str(item.get("Name", "")).lower()
                for item in (value or {}).get("Properties") or []}
            for product, value in answer["Products"].items()}
    # The error is not shown, as it can hold the URL and so the key. The
    # test's own call to the service then says what went wrong.
    except Exception:  # pylint: disable=broad-exception-caught
        return None
    _accessible[(endpoint, resource_key)] = carried
    return carried


def forget_accessible_properties():
    """Forgets the lists of properties read so far."""
    _accessible.clear()


def missing_from_key(wanted, names=RESOURCE_KEY_NAMES, endpoint=None):
    """What to fail with when the resource key set under the names does not
    include every property the test reads, or None when it does.

    wanted maps the data key of each product to the names of the
    properties the test reads from it. A tuple in place of a name stands
    for names any one of which will do. An empty list of names asks only
    that the key carries some property of the product. endpoint is the
    cloud service to ask, which is cloud_endpoint() when it is None.

    None is also given when no key is set, as the test skips then, and when
    the service's list of the key's properties could not be read, as the
    test's own call then says what went wrong.
    """
    resource_key = find_resource_key(names)
    if not resource_key:
        return None
    carried = accessible_properties(
        endpoint or cloud_endpoint(), resource_key)
    if carried is None:
        return None
    for product, properties in wanted.items():
        listed = carried.get(product.lower())
        if not listed and not properties:
            return lacks_product(product, names)
        for property_name in properties:
            choices = (property_name,) if isinstance(property_name, str) \
                else tuple(property_name)
            if not any(choice.lower() in (listed or ())
                       for choice in choices):
                return lacks_property(property_name, product, names)
    return None


def no_resource_key(product, asks_for, several=False,
                    names=RESOURCE_KEY_NAMES):
    """What to skip with when no resource key is set.

    product names the product the key has to carry, with its article, as in
    "the device product". asks_for says what the test asks the service for.
    several is true where the message stands for a group of tests.
    """
    if several:
        opening = ("These tests call the live 51Degrees cloud service, so "
                   "they need a resource key")
        asker = "the tests ask"
    else:
        opening = ("This test calls the live 51Degrees cloud service, so "
                   "it needs a resource key")
        asker = "the test asks"
    return (
        f"{opening} and there is nothing to fall back on. "
        f"{', '.join(names)} is not set. The key has to "
        f"carry {product}, because {asker} the service for {asks_for}. To "
        f"see the products a key carries, open {ACCESSIBLE_PROPERTIES_URL}. "
        f"Create a key at {CREATE_KEY_URL}.")


def answered_without(thing, reason, product, names=RESOURCE_KEY_NAMES):
    """What to fail with when the cloud answered the resource key set under
    the names without the thing asked for. reason is the cloud's null
    reason, or None when it gave none. The message names the variable that
    holds the key, never the key."""
    return (
        f"The resource key in {' or '.join(names)} got an answer from the "
        f"live 51Degrees cloud service without {thing} "
        f"({reason or 'no reason given'}), which is what a key that does "
        f"not carry {product} gets. To see the products a key carries, "
        f"open {ACCESSIBLE_PROPERTIES_URL}.")
