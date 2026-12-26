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


"""
The agent signature example, run as a person runs it, from a folder other
than its own, prints the outcome and IsCrawler of each of its four requests
and ends with the Find out more section. The pipeline the readme shows runs
too.
"""

import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile

from fiftyone_pipeline_agentsignature import evaluator

from .signing import (
    AGENT_DIRECTORY_URL, ED25519_TEST_KEY, directory_json, sign)
from .stub_http import StubHttpClient
from .test_element import device_detection

EXAMPLE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "examples",
    "agent_signature.py")
README = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "readme.md")
RUN_TIMEOUT_SECONDS = 120

EXPECTED_ROWS = [
    ["Request", "AgentSignature", "Reason", "IsCrawler"],
    ["No", "signature", "Absent", "NoSignature", "False"],
    ["Signed", "by", "the", "agent", "Verified", "Verified", "True"],
    ["Signature", "changed", "on", "route", "Invalid", "SignatureMismatch",
     "True"],
    ["Signed", "for", "another", "purpose", "Invalid", "TagMismatch",
     "False"],
]


def test_the_example_prints_each_outcome_and_where_to_find_out_more():
    with tempfile.TemporaryDirectory() as folder:
        run = subprocess.run(
            [sys.executable, EXAMPLE], cwd=folder, capture_output=True,
            text=True, timeout=RUN_TIMEOUT_SECONDS)
    assert run.returncode == 0, run.stderr
    lines = run.stdout.splitlines()
    assert [line.split() for line in lines[:5]] == EXPECTED_ROWS
    assert "Find out more:" in lines
    links = lines[lines.index("Find out more:") + 1:]
    assert links and all(line.startswith("\t") for line in links)
    for line in links:
        if "51degrees.com" in line:
            assert "utm_source=code&utm_medium=example" \
                "&utm_campaign=51degrees-python" in line


def test_the_readme_pipeline_runs_with_the_default_builder(monkeypatch):
    with open(README, encoding="utf-8") as file:
        snippet = re.search(r"```python\n(.*?)```", file.read(),
                            re.DOTALL).group(1)
    assert "PipelineBuilder()" in snippet
    # The key directory is served from memory rather than the network.
    http = StubHttpClient().add_directory(
        AGENT_DIRECTORY_URL, directory_json(ED25519_TEST_KEY))
    monkeypatch.setattr(evaluator, "UrllibHttpClient", lambda timer: http)
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        exec(snippet, {"device_detection_engine": device_detection(),
                       "evidence": sign().evidence()})
    assert printed.getvalue().split() == ["Verified", "Verified"]
