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

"""
The JavaScript Builder minifies its template once for each combination of
sections and puts each request's values into it. These tests check that the
script is the same, byte for byte, as minifying the whole rendered script,
for many values, settings and requests.
"""

import unittest

from jsmin import jsmin

from fiftyone_pipeline_core.elementdata_dictionary import \
    ElementDataDictionary
from fiftyone_pipeline_core.flowelement import FlowElement
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder

from .classes.acceptseverykeyelement import AcceptsEveryKeyElement

# Property values chosen to reach every part of the JSON: text that could
# end a script element, quotes, backslashes, comment and regular expression
# characters, other scripts, numbers, lists, no value and a property whose
# script is delayed.
VALUES = [
    {"name": "plain", "number": 1, "list": ["a", "b"]},
    {"name": "</script><!-- & ' \" \\ // /* */ /re/g", "number": -2.5,
     "list": []},
    {"name": "é中\U0001F600 tab\tnew\nline", "number": 1e-05,
     "list": ["x, y", "{z}"]},
    {"name": None, "number": 0, "list": ["fodJsonPlaceholder"]},
]

# Evidence for each request, to vary the parameters, host, protocol,
# cookies and the object name.
EVIDENCE = [
    {},
    {"header.host": "example.com", "query.a": "b&c=d e"},
    {"header.host": "example.com", "header.protocol": "http",
     "query.fod-js-enable-cookies": "false",
     "query.fod-js-object-name": "myObj"},
    {"query.fod-js-object-name": "not a name", "query.x": "'\"</script>"},
]

# Builder settings, with and without a callback URL and cookies.
SETTINGS = [
    {},
    {"endpoint": "/json", "host": "h.example", "protocol": "https"},
    {"endpoint": "/json", "enable_cookies": False, "obj_name": "other"},
]


class ValueEngine(FlowElement):
    """Gives the next set of VALUES each request, with a script that is
    delayed every other request."""

    def __init__(self):
        super(ValueEngine, self).__init__()
        self.datakey = "values"
        self.request = 0
        self.properties = {
            "name": {"type": "string"},
            "number": {"type": "double"},
            "list": {"type": "string[]"},
            "javascript": {"type": "javascript",
                           "delayexecution": False},
        }

    def process_internal(self, flowdata):
        values = dict(VALUES[self.request % len(VALUES)])
        values["javascript"] = "console.log('" + str(self.request) + "')"
        self.request += 1
        flowdata.set_element_data(ElementDataDictionary(self, values))


def scripts(settings, minify):
    """The JavaScript for each request, in order, and the builder."""
    pipeline = PipelineBuilder({"javascript_builder_settings": dict(
        settings, minify=minify)}).add(ValueEngine()) \
        .add(AcceptsEveryKeyElement()).build()
    found = []
    for request in range(3 * len(EVIDENCE)):
        with pipeline.create_flowdata() as flowdata:
            flowdata.evidence.add_from_dict(dict(
                EVIDENCE[request % len(EVIDENCE)],
                **{"query.session-id": "abc-123", "query.sequence": "2"}))
            flowdata.process()
            found.append(flowdata.javascriptbuilder.javascript)
    return found, pipeline.get_element("javascriptbuilder")


class MinifyOnceTests(unittest.TestCase):

    def test_script_is_the_whole_script_minified(self):
        for settings in SETTINGS:
            with self.subTest(settings=settings):
                minified, builder = scripts(settings, True)
                plain, _ = scripts(settings, False)
                self.assertEqual([jsmin(script) for script in plain],
                                 minified)
                # Every combination used the template minified once, so the
                # comparison above covers that route and not the fallback.
                self.assertTrue(builder._minified_parts)
                for cached in builder._minified_parts.values():
                    self.assertIsNotNone(cached[1])

    def test_a_new_template_is_used_after_a_request(self):
        """Code can assign the builder's template at any time, and the next
        script comes from the new template."""
        minified, _ = scripts({}, True)
        pipelines = [
            PipelineBuilder({"javascript_builder_settings": {
                "minify": minify}}).add(ValueEngine())
            .add(AcceptsEveryKeyElement()).build()
            for minify in (True, False)]
        found = []
        for pipeline in pipelines:
            builder = pipeline.get_element("javascriptbuilder")
            scripts_for = []
            for request in range(2):
                if request == 1:
                    builder.template = (
                        "var fodNewTemplate = 1;\n" + builder.template)
                with pipeline.create_flowdata() as flowdata:
                    flowdata.evidence.add_from_dict({
                        "query.session-id": "abc-123",
                        "query.sequence": "2"})
                    flowdata.process()
                    scripts_for.append(flowdata.javascriptbuilder.javascript)
            found.append(scripts_for)
        self.assertEqual(minified[0], found[0][0])
        self.assertIn("fodNewTemplate", found[0][1])
        self.assertEqual(jsmin(found[1][1]), found[0][1])


if __name__ == "__main__":
    unittest.main()
