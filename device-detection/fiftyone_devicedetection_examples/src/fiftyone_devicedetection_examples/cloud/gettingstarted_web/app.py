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


## @example cloud/gettingstarted_web/app.py
#
# @include{doc} example-getting-started-web.txt
# 
# This example is available in full on [GitHub](https://github.com/51Degrees/51degrees-python/blob/main/device-detection/fiftyone_devicedetection_examples/src/fiftyone_devicedetection_examples/cloud/gettingstarted_web/app.py). 
# 
# @include{doc} example-require-resourcekey.txt
# 
# Required PyPi Dependencies:
# - [fiftyone_devicedetection_cloud](https://pypi.org/project/fiftyone-devicedetection-cloud/)
# - [flask](https://pypi.org/project/flask/)
# 
# ## Overview
# 
# The `DeviceDetectionCloudPipelineBuilder` class is used to create a Pipeline instance from the configuration
# that is supplied.
# The fiftyone_pipeline_core.web module contains helpers which deal with
# automatically populating evidence from a web request.
# ```{py}
# flowdata.evidence.add_from_dict(webevidence(request))
# ```
#
# The module can also handling setting response headers (e.g. Accept-CH for User-Agent 
# Client Hints) and serving requests for client-side JavaScript and JSON resources.
# ```{py}
# set_response_header(flowdata, response)
# ```
# 
# The results of detection can be accessed by through the flowdata object once
# processed. This can then be used to interrogate the data.
# ```{py}
# flowdata.process()
# device = flowdata.device
# hardware_vendor = device.hardwarevendor
# ```
# 
# Results can also be accessed in client-side code by using the `fod` object. See the 
# [JavascriptBuilderElement](https://51degrees.com/documentation/apis/pipeline-python/classfiftyone__pipeline__core_1_1javascriptbuilder_1_1_javascript_builder_element.html?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-cloud-gettingstarted_web-app.py&utm_term=top)
# for details on available settings such as changing the `fod` name.
# ```{js}
# window.onload = function () {
#     fod.complete(function(data) {
#         var hardwareName = data.device.hardwarename;
#         alert(hardwareName.join(", "));
#     }
# }
# ```
#
# ## Flow Data and threads
#
# A Flow Data cannot be used by two threads at once. This example creates one
# for each request, uses it only in the code that handles that request, and
# closes it when the request ends. To hand work to another thread or task,
# read the values it needs from the Flow Data first and pass those values,
# not the Flow Data.
#
# ## View
# @include cloud/gettingstarted_web/templates/index.html
#
# ## App

from fiftyone_devicedetection_examples.example_utils import ExampleUtils
from flask import Flask, request, render_template
from flask.helpers import make_response
from fiftyone_devicedetection_cloud.devicedetection_cloud_pipelinebuilder import DeviceDetectionCloudPipelineBuilder
from fiftyone_pipeline_core.logger import Logger
from fiftyone_pipeline_core.web import (
    javascript_response, json_response, webevidence, set_response_header)
import os
import sys

# Where to ask about a paid resource key, for the properties a free key
# does not return.
CONTACT_US = "https://51degrees.com/contact-us?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-cloud-gettingstarted_web-app.py&utm_term=paid-resource-key"

# The properties the page shows, as label and property name, in the order
# of the table in templates/index.html. Whether a property needs a paid
# resource key is not decided here. The key is asked for each one, and any
# it cannot return is named in the note under the table, so the page is
# right for a free key and for a paid one.
DISPLAY_PROPERTIES = [
    ("Hardware Vendor", "hardwarevendor"),
    ("Hardware Name", "hardwarename"),
    ("Device Type", "devicetype"),
    ("Platform Vendor", "platformvendor"),
    ("Platform Name", "platformname"),
    ("Platform Version", "platformversion"),
    ("Browser Vendor", "browservendor"),
    ("Browser Name", "browsername"),
    ("Browser Version", "browserversion"),
    ("Screen width (pixels)", "screenpixelswidth"),
    ("Screen height (pixels)", "screenpixelsheight"),
    ("Device Id", "deviceid"),
]


def get_paid_key_note_html(device):
    """!
    The paid key note for the page, naming the properties the key cannot
    return, or an empty string when it returns them all.
    """
    missing = [label for label, name in DISPLAY_PROPERTIES
               if ExampleUtils.needs_paid_key(device, name)]
    return ExampleUtils.get_paid_key_note_html(missing, CONTACT_US)


# Where to go next, printed when the example ends. The page ends with the
# same links, in templates/index.html.
FIND_OUT_MORE = [
    ("Device detection",
     "https://51degrees.com/device-detection?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-cloud-gettingstarted_web-app.py&utm_term=find-out-more-device-detection"),
    ("Resource keys",
     "https://51degrees.com/documentation/_services__cloud__resource_keys.html?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-cloud-gettingstarted_web-app.py&utm_term=find-out-more-resource-keys"),
    ("Pricing",
     "https://51degrees.com/pricing?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-cloud-gettingstarted_web-app.py&utm_term=find-out-more-pricing"),
    ("Device detection for Python",
     "https://github.com/51Degrees/51degrees-python/tree/main/device-detection"),
]

class GettingStartedWeb():
    app = Flask(__name__)

    def build(self, resource_key, logger):
        # Here we add some callback settings for the page to make a request with extra evidence from the client side, in this case the Flask /json route we will make below

        javascript_builder_settings = {
            "endpoint": "/json",
            "minify": True,
            # The enable_cookies setting is needed if you want to work with results from client-side
            # evidence on the server. For example, precise Apple models or screen dimensions.
            # This will store the results of client-side detection scripts on the client as cookies.
            # On subsequent requests, these cookies will be included in the payload and will be 
            # used by the device detection API when it runs.
            "enable_cookies": True
        }
        pipeline_settings = {
            "resource_key": resource_key,
            "javascript_builder_settings": javascript_builder_settings,
            # Set to True so a failure of one element is recorded on
            # flowdata.errors and the logger rather than raised. A failed
            # request to the cloud service leaves no values to show, so the
            # routes below answer it with 503 or 502 and the error instead.
            # Use False while developing to surface mistakes loudly.
            "suppress_process_exceptions": True,
        }
        # If a cloud endpoint is set in the environment, point the pipeline at it.
        cloud_endpoint = ExampleUtils.get_cloud_endpoint()
        if cloud_endpoint:
            pipeline_settings["cloud_endpoint"] = cloud_endpoint

        builder = DeviceDetectionCloudPipelineBuilder(**pipeline_settings)

        # The builder adds the browserderived engine, which this page leaves
        # out. The browser tests count as done only once the page holds a
        # sealed HumanConfidence, and the package never sends that to the
        # page. With the browserderived engine, the client script would run
        # them again and call the JSON endpoint on every page view.
        builder.flow_elements = [
            element for element in builder.flow_elements
            if element.datakey != "browserderived"]

        GettingStartedWeb.pipeline = builder.add_logger(logger).build()

        return self

    def run(self):

        GettingStartedWeb.app.run(port=int(os.environ.get("_51DEGREES_EXAMPLE_HTTP_PORTS", 5151)))

    # A request whose request to the cloud service failed has no values to
    # show, so it is answered with 503 when the service could not be
    # reached, or 502 when it answered with an error, and the error, with
    # the keys hidden. An empty page would hide what went wrong.
    ExampleUtils.answer_cloud_failures(app, lambda: GettingStartedWeb.pipeline)

    # First we make a JSON route that will be called from the client side and will return
    # a JSON encoded property database using any additional evidence provided by the client.
    # json_response processes the request and sets the cache headers, so a browser keeps a
    # good answer for 30 minutes and never keeps one made while processing failed.

    @staticmethod
    @app.route('/json', methods=['POST'])
    def jsonroute():

        return ExampleUtils.respond_unless_the_cloud_failed(
            json_response, GettingStartedWeb.pipeline, request)

    # Next we serve the client-side JavaScript from its own route. The other
    # Pipeline APIs ship a web integration that intercepts '/51Degrees.core.js'
    # for this, so the page can reference the script by that name. There is no
    # such integration for Flask, so the example wires up the route itself.
    # Query parameters are evidence, so the per-request 'fod-js-enable-cookies'
    # override is picked up and applied by the JavaScriptBuilder engine.

    @staticmethod
    @app.route('/51Degrees.core.js')
    def core_js():

        return ExampleUtils.respond_unless_the_cloud_failed(
            javascript_response, GettingStartedWeb.pipeline, request)

    # In the main route we dynamically update the screen's device property display
    # using the above JSON route

    @staticmethod
    @app.route('/')
    def server():

        # A Flow Data cannot be used by two threads at once, so this one is
        # made for this request, used only here, and closed when the route
        # returns.
        with GettingStartedWeb.pipeline.create_flowdata() as flowdata:

            # Add any information from the request (headers, cookies and additional
            # client side provided information)

            flowdata.evidence.add_from_dict(webevidence(request))

            # Process the flowdata. A failed request to the cloud service
            # is raised, and answered with its error.

            ExampleUtils.process(flowdata)

            response = make_response()

            # Some browsers require that extra HTTP headers are explicitly
            # requested. So set whatever headers are required by the browser in
            # order to return the evidence needed by the pipeline.
            # More info on this can be found at
            # https://51degrees.com/blog/user-agent-client-hints?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-cloud-gettingstarted_web-app.py&utm_term=server

            set_response_header(flowdata, response)

            # Generate the HTML
            response.set_data(render_template(
                'index.html',
                data=flowdata,
                utils=ExampleUtils,
                paid_key_note=get_paid_key_note_html(flowdata.device),
                response=response))

            return response

def main(argv):
    # Use the command line args to get the resource key if present.
    # Otherwise, get it from the environment variable.
    resource_key = argv[0] if len(argv) > 0 else ExampleUtils.get_resource_key() 
    
    # Configure a logger to output to the console.
    logger = Logger(min_level="info")

    if (resource_key):
        GettingStartedWeb().build(resource_key, logger).run()

    else:
        logger.log("error",
            "No resource key specified in environment variable " +
            f"'{ExampleUtils.RESOURCE_KEY_ENV_VAR}'. The 51Degrees " +
            "cloud service is accessed using a 'ResourceKey'. " +
            "For more detail see " +
            "https://51degrees.com/documentation/_services__cloud__resource_keys.html?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-cloud-gettingstarted_web-app.py&utm_term=resource-key-required. " +
            "A resource key with the free properties this example uses " +
            "can be created for free at " +
            "https://51degrees.com/configure/g3gMZdPY?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-cloud-gettingstarted_web-app.py&utm_term=resource-key-required. " +
            "Once complete, populated the environment variable " +
            "mentioned at the start of this message with the key.")

    # Printed once the server stops, or straight away when there is no key.
    ExampleUtils.print_find_out_more(FIND_OUT_MORE)

if __name__ == "__main__":
    main(sys.argv[1:])
