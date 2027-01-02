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

## @example onpremise/gettingstarted_web/app.py
# @brief Getting Started Web Example - On-premise
#
# A simple Flask web application that resolves the IP address of the
# visitor (or an IP supplied as the "client-ip" query parameter) using
# the on-premise IP intelligence engine, and renders a dropdown of
# countries ordered with the most probable country first.
#
# The country names are localized using the visitor's Accept-Language
# header. Append "&translation=fr_FR" to the url to force a language.
#
# Run with:
# ```
# python -m fiftyone_ipintelligence_examples.onpremise.gettingstarted_web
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

from fiftyone_pipeline_core.web import webevidence
from fiftyone_ipintelligence.ipintelligence_pipelinebuilder import IpIntelligencePipelineBuilder
from fiftyone_ipintelligence_examples.example_utils import ExampleUtils
from fiftyone_ipintelligence_examples.onpremise.countries_pipeline import (
    add_country_translation, build_country_options)
from fiftyone_ipintelligence_shared.example_constants import LITE_DATAFILE_NAME

# Where to ask for a copy of the Enterprise data file, tagged with this
# example.
CONTACT_US = "https://51degrees.com/contact-us?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_ipintelligence_examples-src-fiftyone_ipintelligence_examples-onpremise-gettingstarted_web-app.py&utm_term=enterprise-data-file"

# Where to go next, shown at the end of the page and printed when the server
# stops.
FIND_OUT_MORE = [
    ("IP intelligence",
     "https://51degrees.com/ip-intelligence?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_ipintelligence_examples-src-fiftyone_ipintelligence_examples-onpremise-gettingstarted_web-app.py&utm_term=find-out-more-ip-intelligence"),
    ("Enterprise data file",
     "https://51degrees.com/contact-us?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_ipintelligence_examples-src-fiftyone_ipintelligence_examples-onpremise-gettingstarted_web-app.py&utm_term=find-out-more-enterprise-data-file"),
    ("IP intelligence for Python",
     "https://github.com/51Degrees/51degrees-python/tree/main/ip-intelligence"),
    ("IP intelligence engine",
     "https://github.com/51Degrees/51degrees-cxx"),
]

app = Flask(__name__)

pipeline = None


def build_pipeline(data_file):
    global pipeline
    builder = IpIntelligencePipelineBuilder(
        data_file_path = data_file,
        performance_profile = "LowMemory",
        # Usage sharing is on, as it should be in production, because the
        # requests shared improve the data every user gets.
        usage_sharing = True,
        auto_update = False,
        licence_keys = "")
    # Add the country code and countries translation engines on top of the
    # on-premise IP Intelligence engine.
    add_country_translation(builder)
    pipeline = builder.build()
    return pipeline


def get_value(ip_data, property):
    return ExampleUtils.get_human_readable(ip_data, property)


def country_dropdown(translated):
    # Only the Enterprise data file has the country codes the dropdown is
    # built from.
    if not ExampleUtils.has_property(
            pipeline.flow_elements_list["ip"], "CountryCodesGeographical"):
        return (f"<p>The country dropdown {ExampleUtils.NEEDS_ENTERPRISE}. "
                f"<a href=\"{CONTACT_US}\">Contact us</a> for a copy.</p>")

    # The geographical "All" lists are index-aligned: option i is
    # (CountryCodesGeographicalAll[i], CountryNamesGeographicalAllTranslated[i]),
    # most probable country first.
    codes = translated.get("CountryCodesGeographicalAll")
    names = translated.get("CountryNamesGeographicalAllTranslated")
    if not codes.has_value() or not names.has_value():
        return "<p>No country information available in this data file.</p>"
    options = build_country_options(codes.value(), names.value())
    return f"""
    <select id="CountryNamesGeographicalAllTranslated"
            name="CountryNamesGeographicalAllTranslated">
{options}
    </select>"""


@app.route("/")
def index():

    # A Flow Data cannot be used by two threads at once, so this one is made
    # for this request, used only here, and closed when the route returns,
    # which also releases the results of the lookup.
    with pipeline.create_flowdata() as flowdata:

        # Hand the whole request to the pipeline. Each engine takes the
        # Evidence it reads from it, and usage sharing takes the request.
        flowdata.evidence.add_from_dict(webevidence(request))

        # Use the IP address supplied as a query parameter, or fall back
        # to the address of the requester, which behind a proxy needs
        # ProxyFix. See "Behind a proxy" at the top of this file.
        client_ip = request.args.get("client-ip", request.remote_addr)
        flowdata.evidence.add("query.client-ip", client_ip)

        # Supply the browser language so the country names are localized. The
        # Accept-Language header is used by default, overridable with a
        # "translation" query parameter.
        accept_language = request.headers.get("Accept-Language")
        if accept_language:
            flowdata.evidence.add("header.accept-language", accept_language)
        translation = request.args.get("translation")
        if translation:
            flowdata.evidence.add("query.translation", translation)

        # Process the flowdata
        flowdata.process()

        ip_data = flowdata.ip
        translated = flowdata.get("countrynamestranslated")

        # Every value is escaped, so that the page shows it as it is.
        return f"""
        <h2>51Degrees IP Intelligence - Getting Started Web (On-Premise)</h2>
        <p>IP address: {escape(client_ip)}</p>
        <ul>
            <li>Registered Name: {escape(get_value(ip_data, "registeredname"))}</li>
            <li>Registered Owner: {escape(get_value(ip_data, "registeredowner"))}</li>
            <li>Registered Country: {escape(get_value(ip_data, "registeredcountry"))}</li>
        </ul>
        <h3>Country</h3>
        <p>Most probable country first, then every other country alphabetically.</p>
        {country_dropdown(translated)}
        <p>Add ?client-ip=x.x.x.x to the url to lookup a different address, and
        &amp;translation=fr_FR to choose a language.</p>
        {ExampleUtils.get_find_out_more_html(FIND_OUT_MORE)}
        """


def main(data_file = None):
    if not data_file:
        data_file = ExampleUtils.find_file(LITE_DATAFILE_NAME)
    if not data_file:
        raise Exception(
            "Failed to find an IP intelligence data file. Make sure the "
            "data submodule is there, by running "
            "`git submodule update --init --recursive`, and run this "
            "example again to download the file, or supply the path to a "
            "data file as the first command line argument.")
    # The pipeline lives as long as the app, and is closed when the server
    # stops, which releases the native data it holds.
    with build_pipeline(data_file):
        app.run(port=5151, debug=False)

    ExampleUtils.print_find_out_more(FIND_OUT_MORE)


if __name__ == "__main__":
    main()
