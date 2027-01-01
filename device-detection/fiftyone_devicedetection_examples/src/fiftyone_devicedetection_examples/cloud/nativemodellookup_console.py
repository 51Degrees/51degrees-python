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

## @example cloud/nativemodellookup_console.py
# 
# This example shows how to use the 51Degrees Cloud service to lookup the details of a device 
# based on a given 'native model name'. Native model name is a string of characters that are 
# returned from a query to the device's OS. 
# There are different mechanisms to get native model names for 
# [Android devices](https://developer.android.com/reference/android/os/Build#MODEL) and 
# [iOS devices](https://gist.github.com/soapyigu/c99e1f45553070726f14c1bb0a54053b#file-machinename-swift)
# 
# This example is available in full on [GitHub](https://github.com/51Degrees/51degrees-python/blob/main/device-detection/fiftyone_devicedetection_examples/src/fiftyone_devicedetection_examples/cloud/nativemodellookup_console.py). 
# 
# @include{doc} example-require-resourcekey.txt
#
# Required PyPi Dependencies:
# - [fiftyone_devicedetection](https://pypi.org/project/fiftyone-devicedetection/)
#

import sys
from fiftyone_devicedetection_examples.example_utils import ExampleUtils
from fiftyone_pipeline_core.logger import Logger
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_cloudrequestengine.cloudrequestengine import CloudRequestEngine
from fiftyone_devicedetection_shared.constants import Constants
from fiftyone_devicedetection_cloud.hardwareprofile_cloud import HardwareProfileCloud

# Where to go next, printed when the example ends.
FIND_OUT_MORE = [
    ("Device detection",
     "https://51degrees.com/device-detection?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-cloud-nativemodellookup_console.py&utm_term=find-out-more-device-detection"),
    ("Resource keys",
     "https://51degrees.com/documentation/_services__cloud__resource_keys.html?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-cloud-nativemodellookup_console.py&utm_term=find-out-more-resource-keys"),
    ("Pricing",
     "https://51degrees.com/pricing?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-cloud-nativemodellookup_console.py&utm_term=find-out-more-pricing"),
    ("Device detection for Python",
     "https://github.com/51Degrees/51degrees-python/tree/main/device-detection"),
]

# Printed in place of the lookups when the resource key does not carry them.
NO_HARDWARE_LOOKUP = (
    "The resource key does not include HardwarePlatform.Profiles, the "
    "hardware lookup this example needs, so no devices are listed. Create a "
    "resource key that includes it at "
    "https://51degrees.com/configure/QKyYH5XT?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-cloud-nativemodellookup_console.py&utm_term=no-hardware-lookup, "
    "or contact us about it at "
    "https://51degrees.com/contact-us?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-cloud-nativemodellookup_console.py&utm_term=no-hardware-lookup.")

class NativeModelLookupConsole():
    def run(self, resource_key, logger, output, cloudEndPoint = ""):

        output("This example shows the details of devices " +
            "associated with a given 'native model name'.")
        output("The native model name can be retrieved by " +
            "code running on the device (For example, a mobile app).")
        output("For Android devices, see " +
            "https://developer.android.com/reference/android/os/Build#MODEL")
        output("For iOS devices, see " +
            "https://gist.github.com/soapyigu/c99e1f45553070726f14c1bb0a54053b#file-machinename-swift")
        output("----------------------------------------")

        # This example creates the pipeline and engines in code. For a demonstration
        # of how to do this using a configuration file instead, see the TacLookup example.
        # For more information about builders in general see the documentation at
        # https://51degrees.com/documentation/_pipeline_api__concepts__configuration__builders__index.html?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-cloud-nativemodellookup_console.py&utm_term=run
        cloudRequestEngineSettings = { "resource_key": resource_key }

        # If a cloud endpoint has been provided then set the
        # cloud pipeline endpoint. 
        if cloudEndPoint:
            cloudRequestEngineSettings["cloud_endpoint"] = cloudEndPoint
        
        # Create the cloud request engine.
        cloudEngine = CloudRequestEngine(cloudRequestEngineSettings)
        # Create the hardware profile engine to process the response from the
        # request engine.
        propertyKeyedEngine = HardwareProfileCloud()
        # Usage sharing is off for this example, as nothing adds a usage
        # sharing element to this pipeline. In production turn it on, because
        # the requests shared improve the data every user gets, by adding a
        # ShareUsage element (from the fiftyone_pipeline_engines_fiftyone
        # package) after every other element.

        # Create the pipeline using the engines.
        pipeline = PipelineBuilder().add_logger(logger).add(cloudEngine).add(propertyKeyedEngine).build()

        # One pipeline serves every request, so an application makes it once
        # and keeps it for as long as it runs. This one is closed at the end
        # of the with block.
        with pipeline:
            # The hardware engine's properties come from the cloud service's
            # accessible properties for the resource key. Reading those from the
            # cloud request engine asks the cloud service again when the request
            # made while the pipeline was built failed, and raises if it fails
            # again, so a failed request is never taken for a key without the
            # hardware lookup. After that, Profiles is among the hardware
            # engine's properties only when the key carries the lookup.
            cloudEngine.flow_element_properties
            if not any(name.lower() == "profiles"
                       for name in propertyKeyedEngine.get_properties()):
                output(NO_HARDWARE_LOOKUP)
                ExampleUtils.print_find_out_more(FIND_OUT_MORE, output)
                return

            # Pass a native model into the pipeline and list the matching devices.
            self.analyseModel(self._nativeModel1, pipeline, output)
            # Repeat for an alternative native model name.
            self.analyseModel(self._nativeModel2, pipeline, output)

        ExampleUtils.print_find_out_more(FIND_OUT_MORE, output)

    def analyseModel(self, nativemodel, pipeline, output):
        # Create the FlowData instance. It is for one request, and is closed
        # at the end of the with block, once the values needed have been read.
        with pipeline.create_flowdata() as data:
            # Add the native model key as evidence.
            data.evidence.add(Constants.EVIDENCE_QUERY_NATIVE_MODEL_KEY, nativemodel)
            # Process the supplied evidence.
            data.process()
            output("Which devices are associated with the " +
                f"native model name '{nativemodel}'?")
            # The 'hardware.profiles' list holds one entry for each device.
            # This is the same interface used for standard device detection, so we have
            # access to all the same properties.
            profiles = data.hardware.profiles

            if len(profiles) == 0:
                output("\tNo devices are associated with this native model name.")
                return

            for device in profiles:
                vendor = ExampleUtils.get_human_readable(device, "hardwarevendor")
                name = ExampleUtils.get_human_readable(device, "hardwarename")
                model = ExampleUtils.get_human_readable(device, "hardwaremodel")
                output(f"\t{vendor} {name} ({model})")

    # Example values to use when looking up device details from native model names.
    _nativeModel1 = "SC-03L"
    _nativeModel2 = "iPhone11,8"

def main(argv):
    # Use the command line args to get the resource key if present.
    # Otherwise, get it from the environment variable.
    resource_key = argv[0] if len(argv) > 0 else ExampleUtils.get_resource_key() 
    
    # Configure a logger to output to the console.
    logger = Logger()

    if (resource_key):
        NativeModelLookupConsole().run(resource_key, logger, print)
    else:
        logger.log("error",
            "No resource key specified on the command line or in the " +
            f"environment variable '{ExampleUtils.RESOURCE_KEY_ENV_VAR}'. " +
            "The 51Degrees cloud service is accessed using a 'ResourceKey'. " +
            "For more information " +
            "see https://51degrees.com/documentation/_services__cloud__resource_keys.html?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-cloud-nativemodellookup_console.py&utm_term=resource-key-required. " +
            "Native model lookup is not available as a free service. This means that " +
            "you will first need a license key, which can be purchased from our " +
            "pricing page: https://51degrees.com/pricing?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-cloud-nativemodellookup_console.py&utm_term=resource-key-required. Once this is done, a resource " +
            "key with the properties required by this example can be created at " +
            "https://51degrees.com/configure/QKyYH5XT?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-cloud-nativemodellookup_console.py&utm_term=resource-key-required. You can now populate the " +
            "environment variable mentioned at the start of this message with the " +
            "resource key or pass it as the first argument on the command line.")
        ExampleUtils.print_find_out_more(FIND_OUT_MORE)

if __name__ == "__main__":
    main(sys.argv[1:])
