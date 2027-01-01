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

"""!
Helpers shared by the examples, for reading their settings from the
environment and for turning property values into text.
"""

import html
import os
import sys
import urllib.parse

import requests
from fiftyone_pipeline_cloudrequestengine.cloudrequestexception import (
    CloudRequestException)


class ExampleUtils:

    # The environment variable the examples read the resource key from.
    # Every 51Degrees resource key variable starts with
    # "_51DEGREES_RESOURCE_KEY".
    RESOURCE_KEY_ENV_VAR = "_51DEGREES_RESOURCE_KEY"

    # The environment variable the examples read a licence key from, to use
    # in place of a resource key.
    LICENSE_KEY_ENV_VAR = "_51DEGREES_LICENSE_KEY"

    # The environment variable naming a cloud service other than the public
    # one, for example one hosted privately. The value includes the api/v4
    # path, as in https://cloud.51degrees.com/api/v4/.
    CLOUD_ENDPOINT_ENV_VAR = "_51DEGREES_CLOUD_ENDPOINT"

    # The environment variable holding the origin to send with each request
    # to the cloud service, for a resource key limited to particular
    # domains, which only answers a request whose origin is one of them.
    CLOUD_REQUEST_ORIGIN_ENV_VAR = "_51DEGREES_CLOUD_REQUEST_ORIGIN"

    # The text shown for a value the results do not hold.
    UNKNOWN = "Unknown"

    @staticmethod
    def get_resource_key():
        return ExampleUtils.__get_env_variable(
            ExampleUtils.RESOURCE_KEY_ENV_VAR)

    @staticmethod
    def get_license_key():
        return ExampleUtils.__get_env_variable(
            ExampleUtils.LICENSE_KEY_ENV_VAR)

    @staticmethod
    def get_cloud_endpoint():
        return ExampleUtils.__get_env_variable(
            ExampleUtils.CLOUD_ENDPOINT_ENV_VAR)

    @staticmethod
    def get_cloud_request_origin():
        return ExampleUtils.__get_env_variable(
            ExampleUtils.CLOUD_REQUEST_ORIGIN_ENV_VAR)

    @staticmethod
    def __get_env_variable(name):
        """!
        The value of the environment variable name, or an empty string.
        """

        return os.environ.get(name) or ""

    @staticmethod
    def name_values(section, property_names):
        """!
        The names a request to the cloud service uses for properties of one
        section of its answer, each as "section.property".
        """

        return [f"{section}.{name}" for name in property_names]

    @staticmethod
    def get_element(flowdata, datakey):
        """!
        The results of one engine, or None when the flow data holds none.
        After a failed cloud request a cloud engine's results are there with
        no values, and get_value gives None for each of them.
        """

        try:
            return flowdata.get(datakey)
        except Exception:
            return None

    @staticmethod
    def get_value(element_data, property_name):
        """!
        The value of a property, or None when the results do not include
        the property at all. Reading a property the key in use does not
        carry raises, so a page or report that lists a fixed set of
        properties reads each one through here.
        """

        if element_data is None:
            return None
        try:
            return element_data.get(property_name)
        except Exception:
            return None

    @staticmethod
    def format_value(value, decimals=None):
        """!
        A property value as text. A list is joined with commas, an entry of
        a weighted value is followed by its weighting as a percentage, and
        decimals sets the number of places a number is shown to.

        The cloud service gives some values inside an object with a "value"
        key, for example the WKT text of an area, so the object's value is
        shown rather than the object.
        """

        if isinstance(value, list):
            return ", ".join(ExampleUtils.format_value(item) for item in value)
        if isinstance(value, dict) and "value" in value:
            if "weighting" in value:
                return (f"{value['value']} "
                        f"({ExampleUtils.as_percentage(value['weighting'])}%)")
            return str(value["value"])
        if decimals is not None and isinstance(value, (int, float)):
            return f"{value:.{decimals}f}"
        return str(value)

    @staticmethod
    def as_percentage(weighting):
        return f"{round(weighting * 100, 2):g}"

    @staticmethod
    def get_human_readable(element_data, property_name, decimals=None):
        """!
        A property value for display.

        A property can be unavailable for three reasons, and each one reads
        differently so the person running the example can tell them apart.
        The property may have a value, it may have no value with the cloud
        service giving a reason (most often that the key in use is not
        entitled to it), or it may not be in the results at all.
        """

        value = ExampleUtils.get_value(element_data, property_name)

        if value is None:
            return (f"{ExampleUtils.UNKNOWN} (the property '{property_name}' "
                    "is not in the results, so the key in use does not "
                    "include it)")

        if value.has_value():
            return ExampleUtils.format_value(value.value(), decimals)

        reason = value.no_value_message()
        if not reason:
            return (f"{ExampleUtils.UNKNOWN} (the cloud service returned no "
                    f"value for '{property_name}' and gave no reason)")

        return f"{ExampleUtils.UNKNOWN} ({reason})"

    # The cloud service gives a property the key in use is not entitled to
    # with no value and a reason that contains this.
    PAID_FEATURE = "paid feature"

    # The properties a free resource key returns, named in lower case as the
    # results hold them. A missing one of these does not mean a paid resource
    # key is needed, whereas any other property the examples show that the key
    # cannot return does.
    FREE_PROPERTIES = frozenset(
        {"ismobile", "devicetype", "country", "javascript"})

    # Where a new resource key is created. A resource key's properties are
    # fixed when it is created, so a property it leaves out needs a new
    # resource key rather than a change to this one.
    CONFIGURE = "https://51degrees.com/configure/?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_cloudrequestengine-examples-src-fiftyone_pipeline_examples-example_utils.py&utm_term=resource-key-required"

    @staticmethod
    def needs_paid_key(element_data, property_name):
        """!
        True when the key in use cannot return the property and the property
        needs a paid resource key. A free property is never counted, so a key
        that leaves one out is not taken to need a paid one. Otherwise the
        results leave the property out, or give it no value with a reason that
        says it is a paid feature.
        """

        if property_name.lower() in ExampleUtils.FREE_PROPERTIES:
            return False
        value = ExampleUtils.get_value(element_data, property_name)
        if value is None:
            return True
        if value.has_value():
            return False
        reason = value.no_value_message() or ""
        return ExampleUtils.PAID_FEATURE in reason.lower()

    @staticmethod
    def get_paid_key_note(missing, contact_us):
        """!
        What to do about the properties the key in use cannot return,
        written once after an example has shown them. A resource key's
        properties are chosen when it is created and cannot be changed, so
        the note says to create a new resource key that includes them, and
        gives the link to contact us for a paid resource key. missing is the
        properties the example shows that the key cannot return, used to tell
        whether a note is needed. The contact link is tagged with the
        example's file, so that an enquiry can be traced to the example.
        """

        return (
            "Some of these properties need a paid Resource Key. A Resource "
            "Key's properties are chosen when it is created and cannot be "
            "changed, so create a new Resource Key that includes them at "
            f"{ExampleUtils.CONFIGURE}\n"
            "A paid Resource Key needs a paid License Key. If you do not have "
            f"one, contact us at {contact_us}")

    @staticmethod
    def get_paid_key_note_html(missing, contact_us):
        """!
        The paid key note as HTML for a page, with each link shown as a link,
        or an empty string when nothing is missing.
        """

        if not missing:
            return ""
        note = html.escape(
            ExampleUtils.get_paid_key_note(missing, contact_us))
        for url in (ExampleUtils.CONFIGURE, contact_us):
            link = html.escape(url)
            note = note.replace(link, f'<a href="{link}">{link}</a>')
        return note

    @staticmethod
    def get_value_or_unknown(element_data, property_name, decimals=None):
        """!
        A property value as text, or "Unknown" when there is none, for use
        where the reason would get in the way, such as a table cell or a
        sentence. decimals sets the number of places a number is shown to.
        """

        value = ExampleUtils.get_value(element_data, property_name)
        if value is None or not value.has_value():
            return ExampleUtils.UNKNOWN
        return ExampleUtils.format_value(value.value(), decimals)

    # The data key of the cloud request engine, under which a Flow Data
    # keeps the error of a request to the cloud service that failed.
    CLOUD_REQUEST_KEY = "cloud"

    # The errors of a failed request to the cloud service that can reach a
    # route as they are, which a web example answers with
    # get_cloud_failure_response, as it does CloudRequestFailed.
    CLOUD_FAILURES = (requests.exceptions.ConnectionError,
                      requests.exceptions.Timeout,
                      CloudRequestException)

    # The errors that mean the cloud service could not be reached or did
    # not answer in time.
    UNREACHABLE = (requests.exceptions.ConnectionError,
                   requests.exceptions.Timeout)

    # Shown in place of a key in a message.
    HIDDEN = "(hidden)"

    @staticmethod
    def process(flowdata):
        """!
        Process the Flow Data, and raise CloudRequestFailed when the
        request to the cloud service failed, whether or not the pipeline
        suppresses process exceptions. A pipeline that suppresses them only
        records the error, and a page made from its results would show
        empty values and nothing of why. One that does not raises the first
        error, which may come from another element that failed for want of
        the cloud's answer.
        """
        try:
            flowdata.process()
        except Exception:
            ExampleUtils.raise_cloud_failure(flowdata)
            raise
        ExampleUtils.raise_cloud_failure(flowdata)

    @staticmethod
    def raise_cloud_failure(flowdata):
        """!
        Raise CloudRequestFailed with the error of the request to the cloud
        service made while the Flow Data was processed, when it failed.
        """
        error = flowdata.errors.get(ExampleUtils.CLOUD_REQUEST_KEY)
        if error is not None:
            raise CloudRequestFailed(error.exception_instance) \
                from error.exception_instance

    @staticmethod
    def respond_unless_the_cloud_failed(respond, pipeline, request):
        """!
        The answer respond gives, being json_response or
        javascript_response from fiftyone_pipeline_core.web, unless the
        request to the cloud service failed, when CloudRequestFailed is
        raised, as process does. respond makes the Flow Data and closes it
        before it returns, so it is given the pipeline through a view that
        keeps the Flow Data it makes, and the errors are read afterwards. A
        request answered with 304 or 412 is not processed, and is answered
        as respond answers it.
        """
        # The ETag is worked out from the evidence keys the cloud request
        # engine accepts, before the request is processed. When the engine
        # could not learn them when it started, it asks again here, and a
        # failure is the cloud's, so it is raised as such.
        try:
            pipeline.get_element(
                ExampleUtils.CLOUD_REQUEST_KEY).get_evidence_key_filter()
        except Exception as error:
            raise CloudRequestFailed(error) from error
        view = _FlowDataKeeper(pipeline)
        try:
            response = respond(view, request)
        except Exception:
            if view.flowdata is not None:
                ExampleUtils.raise_cloud_failure(view.flowdata)
            raise
        if view.flowdata is not None:
            ExampleUtils.raise_cloud_failure(view.flowdata)
        return response

    @staticmethod
    def answer_cloud_failures(app, get_pipeline):
        """!
        Make the Flask application answer each request whose request to
        the cloud service failed as get_cloud_failure_response says, rather
        than with an empty page or a bare 500. get_pipeline gives the
        pipeline in use, whose keys the message hides.
        """
        def answer(error):
            engine = get_pipeline().get_element(ExampleUtils.CLOUD_REQUEST_KEY)
            return ExampleUtils.get_cloud_failure_response(
                error, engine.resource_key, engine.license_key)
        for failure in ExampleUtils.CLOUD_FAILURES + (CloudRequestFailed,):
            app.register_error_handler(failure, answer)

    @staticmethod
    def get_cloud_failure_status(error):
        """!
        The status to answer a failed request to the cloud service with.
        503 Service Unavailable when the service could not be reached or
        did not answer in time, as the example is unable to handle the
        request until it can, which is likely to pass after a while (RFC
        9110 section 15.6.4). 502 Bad Gateway for any other failure, being
        an error the service answered with or an answer that could not be
        used, the status for an invalid response from a server the example
        relies on (RFC 9110 section 15.6.3).
        """
        error = getattr(error, "error", error)
        if isinstance(error, ExampleUtils.UNREACHABLE):
            return 503
        return 502

    @staticmethod
    def get_cloud_failure_message(error, *keys):
        """!
        What went wrong with a request to the cloud service, with each of
        the keys given hidden, as it is and as a URL carries it, and
        without the white space around it, as the cloud request engine
        uses it. An error can name the address it was sent to, which holds
        the resource key.
        """
        if ExampleUtils.get_cloud_failure_status(error) == 503:
            message = "The cloud service could not be reached. "
        else:
            message = "The cloud service gave an answer that could not be " \
                      "used. "
        error = getattr(error, "error", error)
        message += f"{type(error).__name__}: {error}"
        return ExampleUtils.hide_keys(message, *keys)

    @staticmethod
    def hide_keys(text, *keys):
        """!
        The text with each of the keys given hidden, as it is and as a URL
        carries it, and without the white space around it.
        """
        forms = set()
        for key in keys:
            for value in (key or "", (key or "").strip()):
                if value:
                    forms.update((value, urllib.parse.quote(value, safe=""),
                                  urllib.parse.quote_plus(value)))
        for form in sorted(forms, key=len, reverse=True):
            text = text.replace(form, ExampleUtils.HIDDEN)
        return text

    @staticmethod
    def get_cloud_failure_response(error, *keys):
        """!
        The answer to a request whose request to the cloud service failed,
        as a Flask view returns it: the message, the status and the
        headers. As after any processing error, it carries
        'Cache-Control: private, no-cache' and no ETag, so a browser does
        not keep it.
        """
        return (ExampleUtils.get_cloud_failure_message(error, *keys),
                ExampleUtils.get_cloud_failure_status(error),
                ExampleUtils.CLOUD_FAILURE_HEADERS)

    # The headers of an answer to a failed request to the cloud service.
    CLOUD_FAILURE_HEADERS = {"Content-Type": "text/plain; charset=utf-8",
                             "Cache-Control": "private, no-cache"}


class CloudRequestFailed(Exception):
    """!
    The request to the cloud service failed while a Flow Data was processed.
    error is the error it failed with, whatever its type.
    """

    def __init__(self, error):
        super().__init__(str(error))
        self.error = error


class _FlowDataKeeper:
    """!
    A pipeline as json_response and javascript_response use it, which keeps
    the Flow Data made from it, so its errors can be read once the answer is
    made. Everything else is the pipeline's own.
    """

    def __init__(self, pipeline):
        self._pipeline = pipeline
        self.flowdata = None

    def __getattr__(self, name):
        return getattr(self._pipeline, name)

    def create_flowdata(self):
        self.flowdata = self._pipeline.create_flowdata()
        return self.flowdata
