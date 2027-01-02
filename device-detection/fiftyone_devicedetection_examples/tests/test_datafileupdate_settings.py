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
The data file update example gives its settings in its header comment as
well as in its code. Each one must be a setting the on-premise engine or the
pipeline builder has, because the engine drops a name it doesn't know without
a word. polling_interval is in minutes, so the value shown must fit the text
around it. No pipeline is built, so these tests need no license key and no
data file.
"""

import ast
import inspect
import re
import unittest
from pathlib import Path

from fiftyone_devicedetection_examples.onpremise import datafileupdate_console
from fiftyone_devicedetection_onpremise.devicedetection_onpremise import DeviceDetectionOnPremise

SOURCE = Path(datafileupdate_console.__file__).read_text(encoding="utf-8")

# The comment at the top of the example, without the comment marks.
HEADER = "\n".join(
    line[1:].strip()
    for line in SOURCE[SOURCE.index("## @example"):].split("\nimport ")[0]
    .splitlines())

# A setting as the header shows it, such as "auto_update = True,".
SETTING = re.compile(r"^(\w+) = (.+),$", re.MULTILINE)

# The settings that belong to the pipeline builder and not to the engine.
BUILDER_SETTINGS = {"data_file_update_service", "usage_sharing"}

ENGINE_SETTINGS = set(
    inspect.signature(DeviceDetectionOnPremise.__init__).parameters) - {
        "self", "kwargs"}


def section(heading):
    """The part of the header from a heading to the next aspect shown."""
    start = HEADER.index(heading)
    ends = [HEADER.find(other, start + 1) for other in (
        "# File System Watcher", "# Daily auto-update",
        "# Programmatic update", "# Location")]
    return HEADER[start:min(end for end in ends if end > start)]


def builder_settings():
    """The settings each call of the pipeline builder in the code gives."""
    return [
        keyword.arg for node in ast.walk(ast.parse(SOURCE))
        if isinstance(node, ast.Call)
        and getattr(node.func, "id", None) == "DeviceDetectionPipelineBuilder"
        for keyword in node.keywords]


class DataFileUpdateSettingsTests(unittest.TestCase):

    def assert_known(self, names):
        self.assertTrue(names)
        self.assertEqual(
            set(), set(names) - ENGINE_SETTINGS - BUILDER_SETTINGS)

    def test_each_setting_in_the_header_exists(self):
        self.assert_known([name for name, _ in SETTING.findall(HEADER)])

    def test_each_setting_in_the_code_exists(self):
        self.assert_known(builder_settings())

    def test_the_polling_interval_is_in_minutes(self):
        text = section("# Daily auto-update")
        self.assertIn("frequency in minutes", text)
        self.assertEqual("30", dict(SETTING.findall(text))["polling_interval"])

    def test_the_file_system_watcher_needs_no_license_key(self):
        text = section("# File System Watcher")
        self.assertIn("no license key is needed", text)
        settings = dict(SETTING.findall(text))
        self.assertEqual("True", settings["file_system_watcher"])
        # The watcher has an interval of its own.
        self.assertNotIn("polling_interval", settings)


if __name__ == "__main__":
    unittest.main()
