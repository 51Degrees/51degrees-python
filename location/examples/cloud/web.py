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

## @example cloud/web.py
#
# This example is designed to output location data using the client-side evidence feature of the pipeline.
#
# This example uses the client-side evidence feature of the Pipeline to get location information from the client.
# This information is used to populate properties containing JavaScript snippets, which are then bundled together into a single JavaScript block by the 'JsonBundler' and 'JavaScriptBuilder' elements.
# This JavaScript is then used to obtain the additional evidence from the client and pass it back to the server.
# The Pipeline running on the server then processes this evidence to populate a new JSON result object that is returned to the client.
#
# This example is available in full on [GitHub](https://github.com/51Degrees/51degrees-python/blob/main/location/examples/cloud/web.py)
#
# ## Flow Data and threads
#
# A Flow Data cannot be used by two threads at once. This example creates one
# for each request, uses it only in the code that handles that request, and
# closes it before the request ends. To hand work to another thread or task,
# read the values it needs from the Flow Data first and pass those values,
# not the Flow Data.

from fiftyone_location.location_pipelinebuilder import LocationPipelineBuilder
from fiftyone_pipeline_core.web import json_response, webevidence

# First create the location pipeline with the desired settings.

# You need to create a resource key at https://51degrees.com/configure?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=examples-cloud-web.py&utm_term=top
# and paste it into the code, replacing !!YOUR_RESOURCE_KEY!! below.
# Alternatively, add a _51DEGREES_RESOURCE_KEY environment variable.
import html
import os
import sys
from pathlib import Path

try:
    # Imported as part of a package, as Flask does.
    from .example_utils import (
        answer_cloud_failures, get_paid_key_note_html, needs_paid_key,
        process, respond_unless_the_cloud_failed)
except ImportError:
    # Run as a script, so the helper is read from the folder beside it.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from example_utils import (  # pylint: disable=import-error
        answer_cloud_failures, get_paid_key_note_html, needs_paid_key,
        process, respond_unless_the_cloud_failed)

# Where to ask about a paid resource key, for the properties a free key
# does not return.
CONTACT_US = "https://51degrees.com/contact-us?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=examples-cloud-web.py&utm_term=paid-resource-key"

# Where to go next, shown at the end of the page, and printed when there is
# no resource key.
FIND_OUT_MORE = [
    ("Geolocation",
     "https://51degrees.com/geolocation?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=examples-cloud-web.py&utm_term=find-out-more-geolocation"),
    ("Resource keys",
     "https://51degrees.com/documentation/_services__cloud__resource_keys.html?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=examples-cloud-web.py&utm_term=find-out-more-resource-keys"),
    ("Pricing",
     "https://51degrees.com/pricing?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=examples-cloud-web.py&utm_term=find-out-more-pricing"),
    ("Location for Python",
     "https://github.com/51Degrees/51degrees-python/tree/main/location"),
]


def print_find_out_more():
    """Print the Find out more section, a line of "=" and then each label
    with its link."""
    print("=" * 79)
    print("Find out more:")
    for label, url in FIND_OUT_MORE:
        print(f"\t{label}: {url}")


# The properties the page shows, as the label on the page and the property
# name. The country is free and the road needs a paid resource key, but
# which the key returns is not decided here. The key is asked for each one,
# and any it cannot return is named in the note.
DISPLAY_PROPERTIES = [("Country", "country"), ("Road", "road")]


def paid_key_note_html(location):
    """A paragraph saying what to do about the properties the resource key in
    use cannot return, with the contact link as a link, or nothing when the
    key returns them all."""
    missing = [label for label, name in DISPLAY_PROPERTIES
               if needs_paid_key(location, name)]
    if not missing:
        return ""
    return ("<p id=paid-key-note>" +
            get_paid_key_note_html(missing, CONTACT_US) + "</p>")


def find_out_more_html():
    """The Find out more section for the end of the page. A repository is
    shown by its address, and any other link by its label."""
    items = ""
    for label, url in FIND_OUT_MORE:
        href = html.escape(url)
        label = html.escape(label)
        if url.startswith("https://github.com/"):
            items += f"<li>{label}: <a href=\"{href}\">{href}</a></li>"
        else:
            items += f"<li><a href=\"{href}\">{label}</a></li>"
    return f"<h3>Find out more</h3><ul>{items}</ul>"


resource_key = os.environ.get("_51DEGREES_RESOURCE_KEY")
if not resource_key:
    resource_key = "!!YOUR_RESOURCE_KEY!!"

if resource_key == "!!YOUR_RESOURCE_KEY!!":
    print("""
    You need to create a resource key at
    https://51degrees.com/configure?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=examples-cloud-web.py&utm_term=resource-key-required and set the
    _51DEGREES_RESOURCE_KEY environment variable to it, or paste it into the
    code in place of !!YOUR_RESOURCE_KEY!!.
    To get a resource key set up for this example go to https://51degrees.com/configure/GCrtGh1L?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=examples-cloud-web.py&utm_term=resource-key-required
    """)
    print_find_out_more()
else:

    # Here we add some callback settings for the page to make a request with extra evidence from the client side, in this case the Flask /json route we will make below

    javascript_builder_settings = {
        "endpoint": "/json"
    }

    pipeline = LocationPipelineBuilder(resource_key=resource_key, settings={"javascript_builder_settings": javascript_builder_settings}).build()

    from flask import Flask, request

    app = Flask(__name__)

    # A request whose request to the cloud service failed has no values to
    # show, so it is answered with 503 when the service could not be
    # reached, or 502 when it answered with an error, and the error, with
    # the keys hidden, rather than with a bare 500.
    answer_cloud_failures(app, lambda: pipeline)

    # First we make a JSON route that will be called from the client side and will return
    # a JSON encoded property database using any additional evidence provided by the client.
    # json_response processes the request and sets the cache headers, so a browser keeps a
    # good answer for 30 minutes and never keeps one made while processing failed.

    @app.route('/json', methods=['POST'])
    def jsonroute():

        return respond_unless_the_cloud_failed(
            json_response, pipeline, request)

    # Helper function to get a property value if it exists and return
    # the reason why if it doesn't
    def getValueHelper(flowdata, engine, propertyKey):

        engineProperties = getattr(flowdata, engine)

        propertyValue = getattr(engineProperties, propertyKey)

        if propertyValue.hasValue():
            return propertyValue.value()
        else:
            return propertyValue.no_value_message()

    # In the main route we dynamically update the screen's device property display
    # using the above JSON route

    @app.route('/')
    def server():

        # A Flow Data cannot be used by two threads at once, so this one is
        # made for this request, used only here, and closed once the page's
        # script has been read from it.
        with pipeline.create_flowdata() as flowData:

            # Add any information from the request (headers, cookies and
            # additional client side provided information)

            flowData.evidence.add_from_dict(webevidence(request))

            # Process the flowData. A failed request to the cloud service
            # is raised, and answered with its error.

            process(flowData)

            # The JavaScript created by the pipeline
            javascript = flowData.javascriptbuilder.javascript

            # What to do when the resource key cannot return the country.
            paid_key_note = paid_key_note_html(flowData.location)

        # Generate the HTML
        output = ""

        # Add the JavaScript created by the pipeline
        output += "<script>"
        output += javascript
        output += "</script>"


        output += "<h1>Client side evidence</h1>"

        # Print a button which gets the user's location information
        # This is then sent to the previously specified json endpoint
        # Data comes back from the request and populates the country in the HTML

        output += """

        <p>After you select the "use my location" button below, client side JavaScript will
        update the country field using this information.</p>

        <p>Country: <span id=country></span></p>

        <button type="button" onclick="getLocation()">Use my location</button>

        <script>

        let getLocation = function() {
            fod.complete(function (data) {
                document.getElementById("country").textContent = data.location.country
            }, 'location');
        }
            
        </script>


        """

        output += paid_key_note

        # Where to go next.
        output += find_out_more_html()

        return output
