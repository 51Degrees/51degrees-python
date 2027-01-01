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

## @example onpremise/metadata_console.py
# @brief Metadata Console Example - On-premise
#
# This example shows the metadata the on-premise IP intelligence engine
# gives:
# 1. The tier of the data file in use and the date it was published
# 2. The properties available, each with its type, category, component and
#    description
# 3. The evidence keys the engine accepts, which are the keys that can change
#    the result when they are added to the evidence in the flow data
#
# By default it uses the free Lite data file, which it downloads when it is
# missing.
#
# Required PyPi Dependencies:
# - fiftyone_ipintelligence

import sys
from fiftyone_ipintelligence.ipintelligence_pipelinebuilder import IpIntelligencePipelineBuilder
from fiftyone_ipintelligence_examples.example_utils import ExampleUtils
from fiftyone_pipeline_core.basiclist_evidence_keyfilter import BasicListEvidenceKeyFilter
from fiftyone_pipeline_core.logger import Logger
from fiftyone_ipintelligence_shared.example_constants import LITE_DATAFILE_NAME

# Where to ask for a copy of the Enterprise data file, tagged with this
# example.
CONTACT_US = "https://51degrees.com/contact-us?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_ipintelligence_examples-src-fiftyone_ipintelligence_examples-onpremise-metadata_console.py&utm_term=enterprise-data-file"

# Where to go next, printed when the example ends.
FIND_OUT_MORE = [
    ("IP intelligence",
     "https://51degrees.com/ip-intelligence?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_ipintelligence_examples-src-fiftyone_ipintelligence_examples-onpremise-metadata_console.py&utm_term=find-out-more-ip-intelligence"),
    ("Enterprise data file",
     "https://51degrees.com/contact-us?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_ipintelligence_examples-src-fiftyone_ipintelligence_examples-onpremise-metadata_console.py&utm_term=find-out-more-enterprise-data-file"),
    ("IP intelligence for Python",
     "https://github.com/51Degrees/51degrees-python/tree/main/ip-intelligence"),
    ("IP intelligence engine",
     "https://github.com/51Degrees/51degrees-cxx"),
]


class MetadataConsole():
    def run(self, data_file, logger, output):

        pipeline = IpIntelligencePipelineBuilder(
            data_file_path = data_file,
            performance_profile = "LowMemory",
            # Usage sharing is off for this example. In production turn it on,
            # because the requests shared improve the data every user gets.
            usage_sharing = False,
            auto_update = False,
            licence_keys = "").add_logger(logger).build()

        # The pipeline is closed at the end of the with block, which
        # releases the native data it holds.
        with pipeline:
            engine = pipeline.flow_elements_list["ip"]

            self.output_data_file(pipeline, output)
            self.output_properties(engine, output)
            self.output_evidence_key_details(engine, output)

            if ExampleUtils.is_free_data_file(engine):
                output("")
                output(ExampleUtils.get_enterprise_offer(CONTACT_US))

    def output_data_file(self, pipeline, output):
        # Both are read from the data the engine has loaded, so they follow
        # an update of the data file.
        output("Data file:")
        output(f"  Tier: {ExampleUtils.get_data_file_tier(pipeline)}")
        output("  Published: "
               f"{ExampleUtils.get_data_file_date(pipeline):%Y-%m-%d}")
        output("")

    def output_properties(self, engine, output):
        output("IP Intelligence properties:")
        for property_metadata in engine.properties.values():
            # Each property belongs to one component of the data file, which
            # groups properties that describe the same thing.
            output(f"  {property_metadata['name']} ({property_metadata['type']}) - "
                   f"category: {property_metadata['category']}, "
                   f"component: {property_metadata['component']}")
            if property_metadata.get("description"):
                output(f"      {property_metadata['description']}")
        output("")

    def output_evidence_key_details(self, engine, output):
        evidence_key_filter = engine.get_evidence_key_filter()
        if isinstance(evidence_key_filter, BasicListEvidenceKeyFilter):
            # If the evidence key filter extends BasicListEvidenceKeyFilter
            # then we can display a list of accepted keys.
            output("Accepted evidence keys:")
            for key in evidence_key_filter.list:
                output(f"  {key}")
        else:
            output(f"The evidence key filter has type "
                   f"{type(evidence_key_filter).__name__}. As this does not "
                   f"extend BasicListEvidenceKeyFilter, a list of accepted "
                   f"values cannot be displayed.")


def main(argv):
    data_file = argv[0] if len(argv) > 0 else ExampleUtils.find_file(LITE_DATAFILE_NAME)

    logger = Logger(min_level="info")

    if data_file:
        MetadataConsole().run(data_file, logger, print)
    else:
        logger.log("error",
            "Failed to find an IP intelligence data file. Make sure the "
            "data submodule is there, by running "
            "`git submodule update --init --recursive`, and run this "
            "example again to download the file, or supply the path to a "
            "data file as the first command line argument.")

    ExampleUtils.print_find_out_more(FIND_OUT_MORE)

if __name__ == "__main__":
    main(sys.argv[1:])
