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

"""Helpers the location cloud examples share."""

import html


def get_human_readable(data, property_name):
    """Format a property value for display. A property can have a value, have
    none with a reason the cloud service gave, or not be in the results at
    all, and each one reads differently so the person running the example
    can tell them apart."""
    try:
        value = data.get(property_name)
    except Exception:  # pylint: disable=broad-exception-caught
        value = None
    if value is None:
        return (f"Unknown (the property '{property_name}' is not in the "
                "results, so the current resource key does not include it)")
    if value.has_value():
        result = value.value()
        if isinstance(result, list):
            return ", ".join(str(item) for item in result)
        return result
    reason = value.no_value_message()
    if not reason:
        return (f"Unknown (the cloud service returned no value for "
                f"'{property_name}' and gave no reason)")
    return f"Unknown ({reason})"


# The cloud service gives a property the resource key is not entitled to
# with no value and a reason that contains this.
PAID_FEATURE = "paid feature"

# The properties a free resource key returns, named in lower case as the
# results hold them. A missing one of these does not mean a paid resource key
# is needed, whereas any other property the examples show that the key cannot
# return does.
FREE_PROPERTIES = frozenset(
    {"ismobile", "devicetype", "country", "javascript"})

# Where a new resource key is created. A resource key's properties are fixed
# when it is created, so a property it leaves out needs a new resource key
# rather than a change to this one.
CONFIGURE = ("https://51degrees.com/configure/?utm_source=code&"
             "utm_medium=example&utm_campaign=51degrees-python&"
             "utm_content=examples-cloud-example_utils.py&"
             "utm_term=resource-key-required")


def needs_paid_key(data, property_name):
    """True when the resource key in use cannot return the property and the
    property needs a paid resource key. A free property is never counted, so
    a key that leaves one out is not taken to need a paid one. Otherwise the
    results leave the property out, or give it no value with a reason that
    says it is a paid feature."""
    if property_name.lower() in FREE_PROPERTIES:
        return False
    try:
        value = data.get(property_name)
    except Exception:  # pylint: disable=broad-exception-caught
        return True
    if value is None:
        return True
    if value.has_value():
        return False
    reason = value.no_value_message() or ""
    return PAID_FEATURE in reason.lower()


def get_paid_key_note(missing, contact_us):
    """What to do about the properties the resource key in use cannot
    return, written once after an example has shown them. A resource key's
    properties are chosen when it is created and cannot be changed, so the
    note says to create a new resource key that includes them, and gives the
    link to contact us for a paid resource key. missing is the properties the
    example shows that the key cannot return, used to tell whether a note is
    needed. The contact link is tagged with the example's file, so that an
    enquiry can be traced to the example."""
    return (
        "Some of these properties need a paid Resource Key. A Resource Key's "
        "properties are chosen when it is created and cannot be changed, so "
        "create a new Resource Key that includes them at "
        f"{CONFIGURE}\n"
        "A paid Resource Key needs a paid License Key. If you do not have "
        f"one, contact us at {contact_us}")


def get_paid_key_note_html(missing, contact_us):
    """The paid key note as HTML for a page, with each link shown as a link,
    or an empty string when nothing is missing."""
    if not missing:
        return ""
    note = html.escape(get_paid_key_note(missing, contact_us))
    for url in (CONFIGURE, contact_us):
        link = html.escape(url)
        note = note.replace(link, f'<a href="{link}">{link}</a>')
    return note
