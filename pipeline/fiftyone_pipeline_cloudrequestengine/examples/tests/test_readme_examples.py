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

# The readme is the only way a developer finds an example and the command
# that runs it. The Human Confidence example was added without a readme
# entry, so nobody following the documentation could find or run it. These
# tests fail when a runnable example is missing from the readme, or when
# the readme's install would need files that only CI writes.

import pathlib
import re
import unittest

EXAMPLES = pathlib.Path(__file__).resolve().parent.parent
SOURCE = EXAMPLES / "src"
README = (EXAMPLES / "readme.md").read_text(encoding="utf-8")


def runnable_modules():
    """The dotted name of each module or package `python -m` can run."""
    modules = []
    for path in sorted(SOURCE.rglob("*.py")):
        relative = path.relative_to(SOURCE).with_suffix("")
        if path.name == "__main__.py":
            modules.append(".".join(relative.parent.parts))
            continue
        # A package with a __main__.py is run by its own name, which
        # covers the modules inside it.
        if (path.parent / "__main__.py").exists():
            continue
        text = path.read_text(encoding="utf-8")
        if re.search(r"^if __name__ == [\"']__main__[\"']:", text,
                     re.MULTILINE) is not None:
            modules.append(".".join(relative.parts))
    return modules


class ReadmeExamplesTests(unittest.TestCase):

    def test_there_are_runnable_examples(self):
        # Guards the next test, which would pass on an empty list.
        self.assertGreater(len(runnable_modules()), 0)

    def test_every_runnable_example_has_its_run_command(self):
        for module in runnable_modules():
            with self.subTest(module=module):
                # assertIn would print the whole readme on a failure.
                self.assertTrue(f"python -m {module}" in README,
                                f"The readme has no 'python -m {module}'.")

    def test_the_first_install_needs_no_file_only_ci_writes(self):
        # The requirements install the packages of this checkout, which
        # pip refuses until CI has written each one's version.txt, so a
        # fresh clone can't install them. The first install the readme
        # gives has to be one that works from a fresh clone.
        first = re.search(r"pip install ([^\n]+)", README)
        self.assertIsNotNone(first)
        self.assertNotIn("requirements.txt", first.group(1))
