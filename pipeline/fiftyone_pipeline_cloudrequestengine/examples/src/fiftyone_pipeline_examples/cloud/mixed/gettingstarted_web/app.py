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

## @example cloud/mixed/gettingstarted_web/app.py
#
# This example uses device detection and IP intelligence from the 51Degrees
# cloud service within a single Flask web application. It shows device
# detection from the User-Agent and User-Agent Client Hints, the location
# and network of an IP address, the list of countries translated by the
# cloud service, and client-side evidence refining the device results.
#
# Each time the pipeline processes a request, one request to the cloud
# service returns the results of every engine in it.
#
# This example is available in full on [GitHub](https://github.com/51Degrees/51degrees-python/blob/main/pipeline/fiftyone_pipeline_cloudrequestengine/examples/src/fiftyone_pipeline_examples/cloud/mixed/gettingstarted_web/app.py).
#
# To run this example you need a resource key or a licence key.
#
# A resource key carries the list of properties it returns. Create one
# carrying the free device detection and IP intelligence properties at
# https://51degrees.com/configure?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_cloudrequestengine-examples-src-fiftyone_pipeline_examples-cloud-mixed-gettingstarted_web-app.py&utm_term=header
# and set the _51DEGREES_RESOURCE_KEY environment variable to it, or pass it
# as the first argument. The hardware and IP location properties and the
# translated country list the page shows need a paid resource key. The page
# names the hardware and location properties the key cannot return, and
# shows no country list without it.
#
# A licence key can be used on its own instead, by setting the
# _51DEGREES_LICENSE_KEY environment variable to it. A licence key carries
# no list of properties, so the example asks the cloud service for exactly
# the properties the page shows. A licence key identifies an account, so it
# stays on this server. The page and its script only ever talk to this
# server, never to the cloud service.
#
# The pipeline talks to cloud.51degrees.com unless the
# _51DEGREES_CLOUD_ENDPOINT environment variable names another cloud service. A
# resource key limited to particular domains needs one of them in the
# _51DEGREES_CLOUD_REQUEST_ORIGIN environment variable.
#
# Run it from the examples folder, once the requirements there are
# installed, with
# ```
# python -m fiftyone_pipeline_examples.cloud.mixed.gettingstarted_web
# ```
# and open http://localhost:5151, or the port named by the
# _51DEGREES_EXAMPLE_HTTP_PORTS environment variable. Use the form on the page, or add ?client-ip=8.8.8.8 to the
# address, to look up an IP address other than your own.
#
# Results are also available to the page's own JavaScript through the `fod`
# object, which the client-side script creates.
# ```{js}
# fod.complete(function (data) {
#     alert(data.device.browsername + " in " + data.ip.country);
# });
# ```
#
# Required PyPI dependencies:
# - [fiftyone_pipeline_cloudrequestengine](https://pypi.org/project/fiftyone-pipeline-cloudrequestengine/)
# - [flask](https://pypi.org/project/flask/)
#
# ## Flow Data and threads
#
# A Flow Data cannot be used by two threads at once. This example creates one
# for each request, uses it only in the code that handles that request, and
# closes it when the request ends. To hand work to another thread or task,
# read the values it needs from the Flow Data first and pass those values,
# not the Flow Data.

import os
import sys

from flask import Flask, make_response, render_template, request
from werkzeug.middleware.proxy_fix import ProxyFix

from fiftyone_pipeline_cloudrequestengine.cloudrequestexception import (
    CloudRequestException)
from fiftyone_pipeline_core.logger import Logger
from fiftyone_pipeline_core.web import (
    javascript_response, json_response, set_response_header, webevidence)

from fiftyone_pipeline_examples.cloud.engines import (
    CountriesTranslationCloud, DeviceDetectionCloud, IpIntelligenceCloud)
from fiftyone_pipeline_examples.cloud.mixed.pipeline import build_pipeline
from fiftyone_pipeline_examples.example_utils import ExampleUtils

# The device detection properties the page shows, as label and property
# name. The browser tests every language's example shares read the "Device
# Type:" and "Device Id:" rows, so those labels stay as they are.
DEVICE_PROPERTIES = [
    ("Hardware Vendor:", "hardwarevendor"),
    ("Hardware Name:", "hardwarename"),
    ("Device Type:", "devicetype"),
    ("Platform Vendor:", "platformvendor"),
    ("Platform Name:", "platformname"),
    ("Platform Version:", "platformversion"),
    ("Browser Vendor:", "browservendor"),
    ("Browser Name:", "browsername"),
    ("Browser Version:", "browserversion"),
    ("Screen width (pixels):", "screenpixelswidth"),
    ("Screen height (pixels):", "screenpixelsheight"),
    ("Device Id:", "deviceid"),
]

# The IP intelligence properties the page shows as text, as label, property
# name and the number of decimal places to show a number to.
IP_PROPERTIES = [
    ("Registered Name:", "registeredname", None),
    ("Registered Owner:", "registeredowner", None),
    ("Registered Country:", "registeredcountry", None),
    ("IP Range Start:", "iprangestart", None),
    ("IP Range End:", "iprangeend", None),
    ("Country:", "country", None),
    ("Country Code:", "countrycode", None),
    ("Country Code 3:", "countrycode3", None),
    ("Region:", "region", None),
    ("State:", "state", None),
    ("Town:", "town", None),
    ("Latitude:", "latitude", 4),
    ("Longitude:", "longitude", 4),
    ("Areas:", "areas", None),
    ("Accuracy Radius:", "accuracyradiusmin", None),
    ("Time Zone Offset:", "timezoneoffset", None),
]

# The weighted IP intelligence properties, each shown as a list of values
# with their weightings.
WEIGHTED_IP_PROPERTIES = [
    ("Country Codes Geographical:", "countrycodesgeographical"),
    ("Country Codes Population:", "countrycodespopulation"),
]

# The lists the country choice is built from. The code at a position in the
# first names the same country as the translated name at that position in
# the second.
COUNTRY_CODES_PROPERTY = "countrycodesgeographicalall"
COUNTRY_NAMES_PROPERTY = "countrynamesgeographicalalltranslated"

# Where to ask about a paid resource key, for the properties a free key
# does not return.
CONTACT_US = "https://51degrees.com/contact-us?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_cloudrequestengine-examples-src-fiftyone_pipeline_examples-cloud-mixed-gettingstarted_web-app.py&utm_term=paid-resource-key"

# Evidence values longer than this are shortened on the page.
EVIDENCE_DISPLAY_LENGTH = 100

# Where to go next. The page ends with these links, and the example prints
# them when it stops before the page is served.
FIND_OUT_MORE = [
    ("Device detection",
     "https://51degrees.com/device-detection?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_cloudrequestengine-examples-src-fiftyone_pipeline_examples-cloud-mixed-gettingstarted_web-app.py&utm_term=find-out-more-device-detection"),
    ("IP intelligence",
     "https://51degrees.com/ip-intelligence?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_cloudrequestengine-examples-src-fiftyone_pipeline_examples-cloud-mixed-gettingstarted_web-app.py&utm_term=find-out-more-ip-intelligence"),
    ("Resource keys",
     "https://51degrees.com/documentation/_services__cloud__resource_keys.html?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_cloudrequestengine-examples-src-fiftyone_pipeline_examples-cloud-mixed-gettingstarted_web-app.py&utm_term=find-out-more-resource-keys"),
    ("Pricing",
     "https://51degrees.com/pricing?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_cloudrequestengine-examples-src-fiftyone_pipeline_examples-cloud-mixed-gettingstarted_web-app.py&utm_term=find-out-more-pricing"),
    ("Pipeline API for Python",
     "https://github.com/51Degrees/51degrees-python/tree/main/pipeline"),
    ("Device detection for Python",
     "https://github.com/51Degrees/51degrees-python/tree/main/device-detection"),
    ("IP intelligence engine",
     "https://github.com/51Degrees/51degrees-cxx"),
]


def print_find_out_more():

    """!
    Print the "Find out more" section, a line of "=" and then each label
    with its link, to standard output. The example prints it when it stops
    before the page is served, which ends with the same links.
    """

    message = ["=" * 79, "Find out more:"]
    for label, url in FIND_OUT_MORE:
        message.append(f"\t{label}: {url}")
    print("\n".join(message) + "\n")


def values():

    """!
    The properties the page shows, as the cloud service names them. A
    request made with a licence key asks for these.
    """

    return (
        ExampleUtils.name_values(
            DeviceDetectionCloud.DATA_KEY,
            [name for _, name in DEVICE_PROPERTIES]) +
        ExampleUtils.name_values(
            IpIntelligenceCloud.DATA_KEY,
            [name for _, name, _ in IP_PROPERTIES] +
            [name for _, name in WEIGHTED_IP_PROPERTIES]) +
        ExampleUtils.name_values(
            CountriesTranslationCloud.DATA_KEY,
            [COUNTRY_CODES_PROPERTY, COUNTRY_NAMES_PROPERTY]))


def create_pipeline(logger, resource_key=None, license_key=None,
                    cloud_endpoint=None, cloud_request_origin=None):

    """!
    Create the pipeline. A cloud request engine makes one request to the
    cloud service each time flow data is processed, and the engines after
    it read the IP intelligence, translated country names and device
    detection results from the answer. The PipelineBuilder adds the
    elements that write the client-side JavaScript and set the response
    headers.

    The key in use has to carry device detection or IP intelligence
    properties. The page shows as unknown whatever the key does not carry,
    and shows no country list without the translated country names.
    """

    pipeline_settings = {
        "javascript_builder_settings": {
            # The client-side script posts the evidence it gathers to this
            # route of the example, which answers with refined results.
            "endpoint": "/json",
            "minify": True,
            # Store the client-side results as cookies, so later requests
            # carry them to the server and server-side detection uses them,
            # for example to tell the precise model of an Apple device.
            "enable_cookies": True,
        },
        # Record a processing failure in the flow data instead of raising
        # it, so the page still renders, for example with only one of the
        # products. A failed request to the cloud service leaves no values
        # to show, so the routes answer it with 503 or 502 and the error
        # instead. Set to False while developing to see failures straight
        # away.
        "suppress_process_exceptions": True,
    }

    return build_pipeline(
        logger,
        values(),
        resource_key=resource_key,
        license_key=license_key,
        cloud_endpoint=cloud_endpoint,
        cloud_request_origin=cloud_request_origin,
        pipeline_settings=pipeline_settings,
        # The page runs the client-side script, so a licence key also asks
        # for the properties that script needs.
        client_side=True)


def create_app(pipeline):

    """!
    Create the Flask application that serves the example page, the
    client-side script and the client-side callback.
    """

    # Serve the files in the static folder from the root, so the stylesheet
    # is at /css and the script at /js, as in the examples for the other
    # languages.
    app = Flask(__name__, static_url_path="")

    # Take the visitor's address from the X-Forwarded-For header a reverse
    # proxy adds (for example ngrok, a load balancer or nginx), so IP
    # intelligence looks up the visitor rather than the proxy. Only do this
    # when a proxy you control sits in front of the application, as anyone
    # else can set the header to any address.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

    # A request whose request to the cloud service failed has no values to
    # show, so it is answered with 503 when the service could not be
    # reached, or 502 when it answered with an error, and the error, with
    # the keys hidden. An empty page would hide what went wrong.
    ExampleUtils.answer_cloud_failures(app, lambda: pipeline)

    @app.route("/")
    def index():

        # A Flow Data cannot be used by two threads at once, so this one is
        # made for this request, used only here, and closed when the route
        # returns.
        with pipeline.create_flowdata() as flowdata:

            # Add the evidence from the request, being its headers, cookies,
            # query parameters and client address, along with any form
            # fields the client-side script posts.
            flowdata.evidence.add_from_dict(webevidence(request))

            # A failed request to the cloud service is raised, and answered
            # with its error.
            ExampleUtils.process(flowdata)

            response = make_response()

            # Some browsers only send User-Agent Client Hints that are asked
            # for, so set the Accept-CH header the results call for. More
            # about this at https://51degrees.com/blog/user-agent-client-hints?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_cloudrequestengine-examples-src-fiftyone_pipeline_examples-cloud-mixed-gettingstarted_web-app.py&utm_term=index
            set_response_header(flowdata, response)

            response.set_data(render_template(
                "index.html", **page_model(flowdata)))

            return response

    # The other Pipeline APIs ship web integrations that serve the
    # client-side script at '/51Degrees.core.js', so the page refers to it by
    # that name. There is no such integration for Flask, so the example adds
    # the route itself. javascript_response and json_response process the
    # request and set the cache headers, so a browser keeps a good answer
    # for 30 minutes and never keeps one made while processing failed.
    @app.route("/51Degrees.core.js")
    def core_js():

        return ExampleUtils.respond_unless_the_cloud_failed(
            javascript_response, pipeline, request)

    # The client-side script posts the evidence it gathers here, and gets
    # back the results of processing it as JSON.
    @app.route("/json", methods=["POST"])
    def json_results():

        return ExampleUtils.respond_unless_the_cloud_failed(
            json_response, pipeline, request)

    return app


def page_model(flowdata):

    """!
    The values the page template shows.
    """

    device = ExampleUtils.get_element(flowdata, DeviceDetectionCloud.DATA_KEY)
    ip = ExampleUtils.get_element(flowdata, IpIntelligenceCloud.DATA_KEY)
    countries = ExampleUtils.get_element(
        flowdata, CountriesTranslationCloud.DATA_KEY)

    # Look up the address the visitor typed into the form, or else the
    # visitor's own address.
    client_ip = request.args.get("client-ip", "").strip()
    if client_ip:
        lookup_ip = client_ip
        ip_message = f"Showing location data for: {client_ip}"
    else:
        lookup_ip = request.remote_addr
        ip_message = "Showing location data for your IP address"

    device_message = None
    if device is not None:
        device_message = (
            "You are using "
            f"{ExampleUtils.get_value_or_unknown(device, 'browsername')} on "
            f"{ExampleUtils.get_value_or_unknown(device, 'platformname')} "
            f"({ExampleUtils.get_value_or_unknown(device, 'devicetype')})")

    # A cell shows "Unknown" for a property with no value, whatever the
    # reason, which keeps the tables easy to read. The console example
    # prints the reason.
    ip_rows = [
        ip_row(label,
               text=ExampleUtils.get_value_or_unknown(ip, name, decimals))
        for label, name, decimals in IP_PROPERTIES]
    ip_rows += [
        weighted_row(label, ip, name)
        for label, name in WEIGHTED_IP_PROPERTIES]
    ip_rows.append(ip_row(
        "Countries (geographical):", options=country_options(countries)))

    # Name the properties the key cannot return, once, under the tables.
    # Which of them need a paid resource key is not fixed here. The key is
    # asked for each shown property, so the page is right whatever it
    # includes.
    missing = [
        label.rstrip(":")
        for element_data, properties in (
            (device, DEVICE_PROPERTIES),
            (ip, [(label, name) for label, name, _ in IP_PROPERTIES]))
        for label, name in properties
        if ExampleUtils.needs_paid_key(element_data, name)]

    return {
        "device_message": device_message,
        "paid_key_note": ExampleUtils.get_paid_key_note_html(
            missing, CONTACT_US),
        "device_rows": [
            (label, ExampleUtils.get_value_or_unknown(device, name))
            for label, name in DEVICE_PROPERTIES],
        "ip_message": ip_message,
        "lookup_ip": lookup_ip,
        "ip_rows": ip_rows,
        "evidence_rows": evidence_rows(flowdata),
    }


def ip_row(label, text=None, entries=None, options=None, not_found=False):

    """!
    One row of the IP intelligence table. The template shows whichever of
    text, the entries of a weighted property and the country options the
    row holds. It says so when the results do not include a weighted
    property, and when the list of country options is empty.
    """

    return {
        "label": label,
        "text": text,
        "entries": entries,
        "options": options,
        "not_found": not_found,
    }


def weighted_row(label, element_data, property_name):

    """!
    The row for a weighted property, holding its entries as (value,
    percentage) pairs when it has a value, and the reason the cloud service
    gave when it has none.
    """

    value = ExampleUtils.get_value(element_data, property_name)
    if value is None:
        return ip_row(label, not_found=True)
    if not value.has_value():
        return ip_row(label, text=value.no_value_message() or "(no value)")
    return ip_row(label, entries=[
        (item.get("value"), ExampleUtils.as_percentage(item["weighting"]))
        for item in value.value()
        if isinstance(item, dict) and "weighting" in item])


def country_options(countries):

    """!
    Every country as a (code, translated name) pair, in the order of the
    country code list, or an empty list when the cloud service returned no
    list. The code and name lists are aligned by position.
    """

    codes = ExampleUtils.get_value(countries, COUNTRY_CODES_PROPERTY)
    names = ExampleUtils.get_value(countries, COUNTRY_NAMES_PROPERTY)
    if (codes is None or names is None or
            not codes.has_value() or not names.has_value()):
        return []
    codes, names = codes.value(), names.value()
    if not codes or len(codes) != len(names):
        return []
    return list(zip(codes, names))


def evidence_rows(flowdata):

    """!
    The evidence the request supplied, as key and value pairs, with long
    values shortened.
    """

    rows = []
    for key, value in flowdata.evidence.get_all().items():
        text = str(value)
        if len(text) > EVIDENCE_DISPLAY_LENGTH:
            text = text[:EVIDENCE_DISPLAY_LENGTH] + "..."
        rows.append((key, text))
    return rows


def main(argv):

    # A resource key given on the command line is used as it is. Otherwise
    # the keys come from the environment, where a licence key is used in
    # place of a resource key.
    if len(argv) > 0:
        resource_key, license_key = argv[0], ""
    else:
        resource_key = ExampleUtils.get_resource_key()
        license_key = ExampleUtils.get_license_key()

    # Configure a logger to output to the console.
    logger = Logger(min_level="info")

    if not (resource_key or license_key):
        logger.log("error",
            "No key specified in the environment variable "
            f"'{ExampleUtils.RESOURCE_KEY_ENV_VAR}' or "
            f"'{ExampleUtils.LICENSE_KEY_ENV_VAR}'. The 51Degrees cloud "
            "service is accessed using a resource key or a licence key. For "
            "more information see "
            "https://51degrees.com/documentation/_services__cloud__resource_keys.html?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_cloudrequestengine-examples-src-fiftyone_pipeline_examples-cloud-mixed-gettingstarted_web-app.py&utm_term=resource-key-required. "
            "A resource key carrying the free device detection and IP "
            "intelligence properties this example uses can be created for "
            "free at "
            "https://51degrees.com/configure?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_cloudrequestengine-examples-src-fiftyone_pipeline_examples-cloud-mixed-gettingstarted_web-app.py&utm_term=resource-key-required. "
            "Once complete, set the first environment variable named at "
            "the start of this message to the key.")
        print_find_out_more()
        return

    try:
        pipeline = create_pipeline(
            logger, resource_key, license_key,
            ExampleUtils.get_cloud_endpoint(),
            ExampleUtils.get_cloud_request_origin())
    except (ValueError, CloudRequestException) as error:
        # The key carries nothing the example shows, or the cloud service
        # refused it, for example because the key is limited to domains
        # that do not include the origin sent.
        logger.log("error", str(error))
        print_find_out_more()
        sys.exit(1)

    create_app(pipeline).run(port=int(os.environ.get(
        "_51DEGREES_EXAMPLE_HTTP_PORTS", 5151)))


if __name__ == "__main__":
    main(sys.argv[1:])
