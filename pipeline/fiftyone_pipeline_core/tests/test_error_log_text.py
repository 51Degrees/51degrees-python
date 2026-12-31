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

import unittest
from collections import namedtuple

from fiftyone_pipeline_core.flowelement import FlowElement
from fiftyone_pipeline_core.flowerror import FlowError
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder


class Failing(FlowElement):
    """Raises the error given."""

    def __init__(self, error):
        super(Failing, self).__init__()
        self.datakey = "failing"
        self.error = error

    def process_internal(self, flowdata):
        raise self.error


class Changing(FlowElement):
    """Gives the text of an error with the function given."""

    def __init__(self, datakey, change):
        super(Changing, self).__init__()
        self.datakey = datakey
        self.change = change

    def process_internal(self, flowdata):
        pass

    def error_log_text(self, text, flowdata, error):
        return self.change(text, flowdata, error)


class NoText(Exception):
    """An error that has no text."""

    def __str__(self):
        raise ValueError("no text")


class ErrorLogTextTests(unittest.TestCase):

    def logged(self, error, *others):
        """The FlowData, and what is logged about the error."""
        builder = PipelineBuilder({
            "add_javascript_builder": False,
            "use_setheader_properties": False,
            "suppress_process_exceptions": True}).add(Failing(error))
        for other in others:
            builder.add(other)
        pipeline = builder.build()
        self.addCleanup(pipeline.close)
        entries = []
        pipeline.log = lambda level, message: entries.append(message)
        data = pipeline.create_flowdata()
        data.process()
        self.assertEqual(1, len(entries))
        self.assertIs(error, data.errors["failing"].exception_instance)
        return data, entries[0]

    def test_the_traceback_is_logged(self):
        self.assertIn("ValueError: no route",
                      self.logged(ValueError("no route"))[1])

    def test_an_error_without_text_is_logged(self):
        self.assertIn("NoText", self.logged(NoText())[1])

    def test_each_element_can_change_the_text(self):
        given = []

        def change(text, *others):
            given.append(others)
            return text.replace("route", "way")

        def fail(*_):
            raise ValueError("not this one")

        data, entry = self.logged(
            ValueError("no route"),
            Changing("one", fail), Changing("two", lambda *_: None),
            Changing("three", change))
        self.assertIn("ValueError: no way", entry)
        self.assertIn(
            "no way", data.errors["failing"].exception_traceback)
        self.assertEqual(1, len(given))
        self.assertIs(data, given[0][0])
        self.assertIs(data.errors["failing"].exception_instance, given[0][1])

    def test_an_error_given_to_set_error_is_changed_too(self):
        class Setting(FlowElement):
            """Sets an error and raises none."""

            def __init__(self):
                super().__init__()
                self.datakey = "failing"

            def process_internal(self, flowdata):
                flowdata.set_error(
                    FlowError("failing", ValueError("no"), "no route"))

        pipeline = PipelineBuilder({
            "add_javascript_builder": False,
            "use_setheader_properties": False,
            "suppress_process_exceptions": True}).add(Setting()).add(
                Changing("one", lambda text, *_: text.replace("route", "way"))
            ).build()
        self.addCleanup(pipeline.close)
        entries = []
        pipeline.log = lambda level, message: entries.append(message)
        data = pipeline.create_flowdata()
        data.process()
        self.assertEqual(
            "no way", data.errors["failing"].exception_traceback)
        self.assertEqual(1, len(entries))
        self.assertIn("no way", entries[0])

    def test_an_error_that_cannot_be_written_to_is_kept_and_logged(self):
        fixed = namedtuple("Fixed", (
            "flow_element", "exception_instance", "exception_traceback"))
        bare = namedtuple("Bare", ("flow_element",))
        pipeline = PipelineBuilder({
            "add_javascript_builder": False,
            "use_setheader_properties": False}).add(
                Changing("one", lambda text, *_: text.replace("route", "way"))
            ).build()
        self.addCleanup(pipeline.close)
        entries = []
        pipeline.log = lambda level, message: entries.append(message)
        data = pipeline.create_flowdata()
        error = fixed("failing", ValueError("no"), "no route")
        data.set_error(error)
        self.assertIs(error, data.errors["failing"])
        self.assertEqual("no route", error.exception_traceback)
        # One with no traceback is logged without a text, whether or not it
        # names an element.
        for each in (bare("another"), bare(None),
                     fixed("last", ValueError("no"), None)):
            data.set_error(each)
            self.assertIs(each, data.errors[each.flow_element])
        self.assertEqual(4, len(entries))
        self.assertIn("of failing. \nno way", entries[0])
        self.assertTrue(entries[1].endswith("of another. \n"))
        self.assertTrue(entries[3].endswith("of last. \n"))


if __name__ == "__main__":
    unittest.main()
