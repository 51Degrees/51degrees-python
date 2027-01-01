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
import urllib.parse

import requests
from fiftyone_pipeline_cloudrequestengine.cloudrequestexception import (
    CloudRequestException)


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
CONFIGURE = "https://51degrees.com/configure/?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=examples-cloud-example_utils.py&utm_term=resource-key-required"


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



# The data key of the cloud request engine, under which a Flow Data keeps the
# error of a request to the cloud service that failed.
CLOUD_REQUEST_KEY = "cloud"

# The errors of a failed request to the cloud service that can reach a route
# as they are, which a web example answers with get_cloud_failure_response,
# as it does CloudRequestFailed.
CLOUD_FAILURES = (requests.exceptions.ConnectionError,
                  requests.exceptions.Timeout,
                  CloudRequestException)

# The errors that mean the cloud service could not be reached or did not
# answer in time.
UNREACHABLE = (requests.exceptions.ConnectionError,
               requests.exceptions.Timeout)

# Shown in place of a key in a message.
HIDDEN = "(hidden)"

# The headers of an answer to a failed request to the cloud service.
CLOUD_FAILURE_HEADERS = {"Content-Type": "text/plain; charset=utf-8",
                         "Cache-Control": "private, no-cache"}


class CloudRequestFailed(Exception):
    """The request to the cloud service failed while a Flow Data was
    processed. error is the error it failed with, whatever its type."""

    def __init__(self, error):
        super().__init__(str(error))
        self.error = error


class _FlowDataKeeper:
    """A pipeline as json_response uses it, which keeps the Flow Data made
    from it, so its errors can be read once the answer is made. Everything
    else is the pipeline's own."""

    def __init__(self, pipeline):
        self._pipeline = pipeline
        self.flowdata = None

    def __getattr__(self, name):
        return getattr(self._pipeline, name)

    def create_flowdata(self):
        self.flowdata = self._pipeline.create_flowdata()
        return self.flowdata


def process(flowdata):
    """Process the Flow Data, and raise CloudRequestFailed when the request
    to the cloud service failed, whether or not the pipeline suppresses
    process exceptions. One that does not raises the first error, which may
    come from another element that failed for want of the cloud's answer."""
    try:
        flowdata.process()
    except Exception:
        raise_cloud_failure(flowdata)
        raise
    raise_cloud_failure(flowdata)


def raise_cloud_failure(flowdata):
    """Raise CloudRequestFailed with the error of the request to the cloud
    service made while the Flow Data was processed, when it failed."""
    error = flowdata.errors.get(CLOUD_REQUEST_KEY)
    if error is not None:
        raise CloudRequestFailed(error.exception_instance) \
            from error.exception_instance


def respond_unless_the_cloud_failed(respond, pipeline, request):
    """The answer respond gives, being json_response from
    fiftyone_pipeline_core.web, unless the request to the cloud service
    failed, when CloudRequestFailed is raised, as process does. respond
    makes the Flow Data and closes it before it returns, so it is given the
    pipeline through a view that keeps the Flow Data it makes. A request
    answered with 304 or 412 is not processed, and is answered as respond
    answers it."""
    # The ETag is worked out from the evidence keys the cloud request engine
    # accepts, before the request is processed. When the engine could not
    # learn them when it started, it asks again here, and a failure is the
    # cloud's, so it is raised as such.
    try:
        pipeline.get_element(CLOUD_REQUEST_KEY).get_evidence_key_filter()
    except Exception as error:
        raise CloudRequestFailed(error) from error
    view = _FlowDataKeeper(pipeline)
    try:
        response = respond(view, request)
    except Exception:
        if view.flowdata is not None:
            raise_cloud_failure(view.flowdata)
        raise
    if view.flowdata is not None:
        raise_cloud_failure(view.flowdata)
    return response


def answer_cloud_failures(app, get_pipeline):
    """Make the Flask application answer each request whose request to the
    cloud service failed as get_cloud_failure_response says, rather than
    with a bare 500. get_pipeline gives the pipeline in use, whose keys the
    message hides."""
    def answer(error):
        engine = get_pipeline().get_element(CLOUD_REQUEST_KEY)
        return get_cloud_failure_response(
            error, engine.resource_key, engine.license_key)
    for failure in CLOUD_FAILURES + (CloudRequestFailed,):
        app.register_error_handler(failure, answer)


def get_cloud_failure_status(error):
    """The status to answer a failed request to the cloud service with.
    503 Service Unavailable when the service could not be reached or did not
    answer in time, as the example is unable to handle the request until it
    can, which is likely to pass after a while (RFC 9110 section 15.6.4).
    502 Bad Gateway for any other failure, being an error the service
    answered with or an answer that could not be used, the status for an
    invalid response from a server the example relies on (RFC 9110 section
    15.6.3)."""
    error = getattr(error, "error", error)
    if isinstance(error, UNREACHABLE):
        return 503
    return 502


def get_cloud_failure_message(error, *keys):
    """What went wrong with a request to the cloud service, with each of the
    keys given hidden, as hide_keys does. An error can name the address it
    was sent to, which holds the resource key."""
    if get_cloud_failure_status(error) == 503:
        message = "The cloud service could not be reached. "
    else:
        message = "The cloud service gave an answer that could not be used. "
    error = getattr(error, "error", error)
    message += f"{type(error).__name__}: {error}"
    return hide_keys(message, *keys)


def hide_keys(text, *keys):
    """The text with each of the keys given hidden, as it is and as a URL
    carries it, and without the white space around it, as the cloud request
    engine uses it."""
    forms = set()
    for key in keys:
        for value in (key or "", (key or "").strip()):
            if value:
                forms.update((value, urllib.parse.quote(value, safe=""),
                              urllib.parse.quote_plus(value)))
    for form in sorted(forms, key=len, reverse=True):
        text = text.replace(form, HIDDEN)
    return text


def get_cloud_failure_response(error, *keys):
    """The answer to a request whose request to the cloud service failed, as
    a Flask view returns it: the message, the status and the headers. As
    after any processing error, it carries 'Cache-Control: private,
    no-cache' and no ETag, so a browser does not keep it."""
    return (get_cloud_failure_message(error, *keys),
            get_cloud_failure_status(error), CLOUD_FAILURE_HEADERS)
