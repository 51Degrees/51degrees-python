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

## @example cloud/gettingstarted_web/app.py
# @brief Getting Started Web Example - Cloud
#
# A simple Flask web application that resolves the IP address of the
# visitor (or an IP supplied as the "client-ip" query parameter) using
# the 51Degrees cloud service.
#
# A resource key must be supplied in the `_51DEGREES_RESOURCE_KEY` environment
# variable. Obtain one from https://51degrees.com/configure/?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_ipintelligence_examples-src-fiftyone_ipintelligence_examples-cloud-gettingstarted_web-app.py&utm_term=top
#
# Run with:
# ```
# python -m fiftyone_ipintelligence_examples.cloud.gettingstarted_web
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
# ## Behind a proxy
#
# The visitor's address is the address of the connection. Behind a reverse
# proxy or a load balancer that is the proxy's address, so the page shows the
# proxy's country. The proxy puts the visitor's address in the
# X-Forwarded-For header, but a visitor can send that header too, so this
# example doesn't read it. An application behind a proxy tells Flask how many
# proxies of its own to trust, here one, and request.remote_addr is then the
# visitor's address.
# ```
# from werkzeug.middleware.proxy_fix import ProxyFix
# app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1)
# ```
# Set x_for to the exact number of proxies that add to the header. With none
# in front of the application, leave ProxyFix out, because anyone could then
# choose the address that is looked up.

from flask import Flask, request
from markupsafe import escape

from fiftyone_pipeline_core.logger import Logger
from fiftyone_pipeline_core.web import webevidence
from fiftyone_ipintelligence.ipintelligence_pipelinebuilder import IpIntelligencePipelineBuilder
from fiftyone_ipintelligence_examples.example_utils import ExampleUtils
from fiftyone_ipintelligence_shared.constants import Constants

# Where to ask about a paid resource key, for the properties a free key
# does not return.
CONTACT_US = "https://51degrees.com/contact-us?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_ipintelligence_examples-src-fiftyone_ipintelligence_examples-cloud-gettingstarted_web-app.py&utm_term=paid-resource-key"

# Where to go next, shown at the end of the page.
FIND_OUT_MORE = [
    ("IP intelligence",
     "https://51degrees.com/ip-intelligence?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_ipintelligence_examples-src-fiftyone_ipintelligence_examples-cloud-gettingstarted_web-app.py&utm_term=find-out-more-ip-intelligence"),
    ("Resource keys",
     "https://51degrees.com/documentation/_services__cloud__resource_keys.html?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_ipintelligence_examples-src-fiftyone_ipintelligence_examples-cloud-gettingstarted_web-app.py&utm_term=find-out-more-resource-keys"),
    ("Pricing",
     "https://51degrees.com/pricing?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_ipintelligence_examples-src-fiftyone_ipintelligence_examples-cloud-gettingstarted_web-app.py&utm_term=find-out-more-pricing"),
    ("IP intelligence for Python",
     "https://github.com/51Degrees/51degrees-python/tree/main/ip-intelligence"),
]

app = Flask(__name__)

pipeline = None

# A request whose request to the cloud service failed has no values to show,
# so it is answered with 503 when the service could not be reached, or 502
# when it answered with an error, and the error, with the keys hidden,
# rather than with a bare 500.
ExampleUtils.answer_cloud_failures(app, lambda: pipeline)


def build_pipeline(resource_key):
    global pipeline
    pipeline = IpIntelligencePipelineBuilder(
        resource_key = resource_key).build()
    return pipeline


def get_value(ip_data, property):
    return ExampleUtils.get_human_readable(ip_data, property)


# The properties the page shows, as the label on the page and the property
# name. Which of them a free resource key returns is not fixed here. The
# key is asked for each one, and any it cannot return is named in the note.
DISPLAY_PROPERTIES = [
    ("Registered Name", "registeredname"),
    ("Registered Country", "registeredcountry"),
    ("Country", "country"),
]


def get_paid_key_note_html(ip_data):
    """!
    A paragraph saying what to do about the properties the resource key in
    use cannot return, with the contact link as a link, or nothing when the
    key returns them all.
    """
    missing = [label for label, name in DISPLAY_PROPERTIES
               if ExampleUtils.needs_paid_key(ip_data, name)]
    if not missing:
        return ""
    return ("<p>" +
            ExampleUtils.get_paid_key_note_html(missing, CONTACT_US) +
            "</p>")


@app.route("/")
def index():

    # A Flow Data cannot be used by two threads at once, so this one is made
    # for this request, used only here, and closed when the route returns.
    with pipeline.create_flowdata() as flowdata:

        # Hand the whole request to the pipeline. Each engine takes the
        # Evidence it reads from it.
        flowdata.evidence.add_from_dict(webevidence(request))

        # Use the IP address supplied as a query parameter, or fall back
        # to the address of the requester, which behind a proxy needs
        # ProxyFix. See "Behind a proxy" at the top of this file.
        client_ip = request.args.get("client-ip", request.remote_addr)

        flowdata.evidence.add(Constants.EVIDENCE_QUERY_CLIENT_IP_51D_KEY, client_ip)

        # Process the flowdata. A failed request to the cloud service is
        # raised, and answered with its error.
        ExampleUtils.process(flowdata)

        ip_data = flowdata.ip

        # Every value is escaped, so that the page shows it as it is.
        return f"""
    <h2>51Degrees IP Intelligence - Getting Started Web (Cloud)</h2>
    <p>IP address: {escape(client_ip)}</p>
    <ul>
        <li>Registered Name: {escape(get_value(ip_data, "registeredname"))}</li>
        <li>Registered Country: {escape(get_value(ip_data, "registeredcountry"))}</li>
        <li>Country: {escape(get_value(ip_data, "country"))}</li>
    </ul>
    {get_paid_key_note_html(ip_data)}
    <p>Add ?client-ip=x.x.x.x to the url to lookup a different address.</p>
    {ExampleUtils.get_find_out_more_html(FIND_OUT_MORE)}
    """


def main(resource_key = None):
    if not resource_key:
        resource_key = ExampleUtils.get_resource_key()

    # Configure a logger to output to the console.
    logger = Logger(min_level="info")

    # With no key there is nothing to serve, so say how to get one and
    # start no server.
    if not resource_key:
        logger.log("error",
            "No resource key specified in the environment variable "
            f"'{ExampleUtils.CLOUD_RESOURCE_KEY_ENV_VAR}'. The 51Degrees cloud "
            "service is accessed using a 'ResourceKey'. For more "
            "information see "
            "https://51degrees.com/documentation/_services__cloud__resource_keys.html?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_ipintelligence_examples-src-fiftyone_ipintelligence_examples-cloud-gettingstarted_web-app.py&utm_term=resource-key-required. "
            "A resource key with the free properties this example uses "
            "can be created for free at "
            "https://51degrees.com/configure/?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_ipintelligence_examples-src-fiftyone_ipintelligence_examples-cloud-gettingstarted_web-app.py&utm_term=resource-key-required. "
            "Once complete, populate the environment variable mentioned at "
            "the start of this message with the key.")
    else:
        build_pipeline(resource_key)
        app.run(port=5151, debug=False)

    # Every end, with no key or once the server stops, finishes here.
    ExampleUtils.print_find_out_more(FIND_OUT_MORE)


if __name__ == "__main__":
    main()
