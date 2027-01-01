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
sample-configuration.json lists every option of each element, with its
default. Each list is checked against the element itself, so an option that
is added, or a default that changes, has to be put in the file. The elements
that make no request are then built from it on the free Lite data file, so
these tests need no key and no network.
"""

import importlib
import inspect
import re
import unittest
from pathlib import Path

import json5

from fiftyone_pipeline_cloudrequestengine.cloudrequestengine import CloudRequestEngine
from fiftyone_pipeline_cloudrequestengine.constants import Constants
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder

from fiftyone_devicedetection_examples.example_utils import ExampleUtils
from fiftyone_devicedetection_shared.example_constants import LITE_DATAFILE_NAME

SAMPLE = Path(__file__).resolve().parent.parent / "sample-configuration.json"
TEXT = SAMPLE.read_text(encoding="utf-8")
OPTIONS = json5.loads(TEXT)["PipelineOptions"]
ELEMENTS = {element["elementName"]: element
            for element in OPTIONS["Elements"]}

DATA_FILE = ExampleUtils.find_file(LITE_DATAFILE_NAME)

# The options with no default to compare with.
NO_DEFAULT = {"data_file_path"}

# A setting as an element with a settings dictionary reads it.
READ = re.compile(
    r"""settings(?:\.get\(\s*|\[)"(\w+)"|\(\s*settings,\s*"(\w+)"\)""")


def element_class(name):
    element = ELEMENTS[name]
    return getattr(importlib.import_module(element["elementPath"]), name)


def commented_out(name):
    """The options of an element that the file shows commented out."""
    start = TEXT.index(f'"elementName": "{name}"')
    end = TEXT.find('"elementName":', start + 1)
    return set(re.findall(r'// "(\w+)": ', TEXT[start:end]))


class SampleConfigurationTests(unittest.TestCase):

    def test_every_option_of_a_constructor_is_listed_with_its_default(self):
        for name in ELEMENTS:
            parameters = {
                key: parameter for key, parameter in inspect.signature(
                    element_class(name).__init__).parameters.items()
                if key != "self"
                and parameter.kind is not inspect.Parameter.VAR_KEYWORD}
            if "settings" in parameters:
                continue
            with self.subTest(name):
                listed = ELEMENTS[name].get("elementParameters", {})
                self.assertEqual(
                    set(parameters), set(listed) | commented_out(name))
                for key in set(listed) - NO_DEFAULT:
                    self.assertEqual(
                        parameters[key].default, listed[key], key)

    def test_every_setting_an_element_reads_is_listed(self):
        for name in ("CloudRequestEngine", "JavascriptBuilderElement"):
            with self.subTest(name):
                source = inspect.getsource(element_class(name))
                read = {first or second
                        for first, second in READ.findall(source)
                        if not (first or second).startswith("_")}
                listed = ELEMENTS[name]["elementParameters"]["settings"]
                self.assertEqual(read, set(listed) | commented_out(name))

    def test_the_defaults_of_the_cloud_request_engine(self):
        settings = ELEMENTS["CloudRequestEngine"]["elementParameters"][
            "settings"]
        self.assertEqual(
            Constants.BASE_URL_DEFAULT, settings["cloud_endpoint"])
        self.assertEqual(
            CloudRequestEngine.setting_timeout({}),
            settings["timeout_seconds"])

    @unittest.skipUnless(DATA_FILE, "The free Lite data file was not found.")
    def test_the_elements_can_be_built_from_the_file(self):
        config = json5.loads(TEXT)
        options = config["PipelineOptions"]
        options["Elements"] = [
            element for element in options["Elements"]
            if "cloud" not in element["elementPath"]]
        for element in options["Elements"]:
            if element["elementName"] == "DeviceDetectionOnPremise":
                element["elementParameters"]["data_file_path"] = DATA_FILE
        with PipelineBuilder().build_from_configuration(config) as pipeline:
            self.assertEqual(
                ["sequence", "device", "jsonbundler", "javascriptbuilder",
                 "set-headers", "shareusage"],
                [element.datakey for element in pipeline.flow_elements])


if __name__ == "__main__":
    unittest.main()
