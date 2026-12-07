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

from datetime import datetime, timedelta
from threading import Event, Thread
import html
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path


class ExampleUtils:
    # Timeout used when searching for files.
    FIND_FILES_TIMEOUT_S = 5

    # If data file is older than this number of days then a warning will
    # be displayed.
    DATA_FILE_AGE_WARNING = 30

    # The environment variable used to get the resource key to use when
    # running examples. This follows the 51Degrees convention that every
    # resource key variable starts with "_51DEGREES_RESOURCE_KEY".
    RESOURCE_KEY_ENV_VAR = "_51DEGREES_RESOURCE_KEY"

    # The environment variable the data file update example reads a licence
    # key from.
    LICENSE_KEY_ENV_VAR = "_51DEGREES_LICENSE_KEY"

    # The environment variable naming a cloud service other than the public
    # one.
    CLOUD_ENDPOINT_ENV_VAR = "_51DEGREES_CLOUD_ENDPOINT"

    # The environment variable an on-premise example reads the path of its
    # device detection data file from, when one is given, in place of the
    # file named in its configuration.
    DD_PATH_ENV_VAR = "_51DEGREES_DD_PATH"

    # The data repository's device detection folder, from the root of a
    # checkout of this repository. Each file the data repository links to
    # belongs in this folder, beside its .link file.
    DATA_FOLDER = os.path.join("cxx", "data", "device-detection")

    # Sent with each download, so the downloads these examples make can be
    # counted. It is left out inside GitHub Actions, where the data
    # repository's script names the build instead, so that test runs are
    # not counted as people using the examples.
    DOWNLOAD_SOURCE = "examples-51degrees-python"

    # Shown in place of a value for a property that the data file in use
    # does not have. Every property the examples ask for is in the
    # Enterprise data file.
    NEEDS_ENTERPRISE = "needs the Enterprise data file"

    @staticmethod
    def get_resource_key_from_config(config):
        key = ""
        for element in config["PipelineOptions"]["Elements"]:
            if element["elementName"] == "CloudRequestEngine":
                key = element["elementParameters"]["settings"]["resource_key"]

        return key

    @staticmethod
    def set_resource_key_in_config(config, key):
        for element in config["PipelineOptions"]["Elements"]:
            if element["elementName"] == "CloudRequestEngine":
                element["elementParameters"]["settings"]["resource_key"] = key

    @staticmethod
    def get_data_file_from_config(config):
        file = ""
        for element in config["PipelineOptions"]["Elements"]:
            if element["elementName"] == "DeviceDetectionOnPremise":
                file = element["elementParameters"]["data_file_path"]

        return file

    @staticmethod
    def set_data_file_in_config(config, file):
        for element in config["PipelineOptions"]["Elements"]:
            if element["elementName"] == "DeviceDetectionOnPremise":
                element["elementParameters"]["data_file_path"] = file

    @staticmethod
    def get_human_readable(device, property):
        """!
        Format a property value for display.

        A property can be unavailable for three reasons, and each one reads
        differently so the person running the example can tell them apart.
        The property may have a value, it may have no value with the cloud
        service giving a reason (most often that the resource key is not
        entitled to it), or it may not be in the results at all.
        """

        try:
            value = device.get(property)
        except Exception:
            value = None

        if value is None:
            return (f"Unknown (the property '{property}' is not in the "
                    "results, so the current resource key does not "
                    "include it)")

        if value.has_value():
            result = value.value()
            if isinstance(result, list):
                return ", ".join(str(item) for item in result)
            return result

        reason = value.no_value_message()

        if not reason:
            return (f"Unknown (the cloud service returned no value for "
                    f"'{property}' and gave no reason)")

        return f"Unknown ({reason})"

    # The cloud service gives a property the resource key is not entitled
    # to with no value and a reason that contains this.
    PAID_FEATURE = "paid feature"

    # The properties a free resource key returns, named in lower case as the
    # results hold them. A missing one of these does not mean a paid resource
    # key is needed, whereas any other property the examples show that the key
    # cannot return does.
    FREE_PROPERTIES = frozenset(
        {"ismobile", "devicetype", "country", "javascript"})

    # Where a new resource key is created. A resource key's properties are
    # fixed when it is created, so a property it leaves out needs a new
    # resource key rather than a change to this one.
    CONFIGURE = "https://51degrees.com/configure/?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-example_utils.py&utm_term=resource-key-required"

    @staticmethod
    def needs_paid_key(data, property_name):
        """!
        True when the resource key in use cannot return the property and the
        property needs a paid resource key. A free property is never counted,
        so a key that leaves one out is not taken to need a paid one.
        Otherwise the results leave the property out, or give it no value with
        a reason that says it is a paid feature.
        """

        if property_name.lower() in ExampleUtils.FREE_PROPERTIES:
            return False
        try:
            value = data.get(property_name)
        except Exception:
            return True
        if value is None:
            return True
        if value.has_value():
            return False
        reason = value.no_value_message() or ""
        return ExampleUtils.PAID_FEATURE in reason.lower()

    @staticmethod
    def get_paid_key_note(missing, contact_us):
        """!
        What to do about the properties the resource key in use cannot
        return, written once after an example has shown them. A resource
        key's properties are chosen when it is created and cannot be changed,
        so the note says to create a new resource key that includes them, and
        gives the link to contact us for a paid resource key. missing is the
        properties the example shows that the key cannot return, used to tell
        whether a note is needed. The contact link is tagged with the
        example's file, so that an enquiry can be traced to the example.
        """

        return (
            "Some of these properties need a paid Resource Key. A Resource "
            "Key's properties are chosen when it is created and cannot be "
            "changed, so create a new Resource Key that includes them at "
            f"{ExampleUtils.CONFIGURE}\n"
            "A paid Resource Key needs a paid License Key. If you do not have "
            f"one, contact us at {contact_us}")

    @staticmethod
    def get_paid_key_note_html(missing, contact_us):
        """!
        The paid key note as HTML for a page, with each link shown as a link,
        or an empty string when nothing is missing.
        """

        if not missing:
            return ""
        note = html.escape(
            ExampleUtils.get_paid_key_note(missing, contact_us))
        for url in (ExampleUtils.CONFIGURE, contact_us):
            link = html.escape(url)
            note = note.replace(link, f'<a href="{link}">{link}</a>')
        return note

    @staticmethod
    def get_missing_evidence_file_message(file_name, argument):
        """!
        The message shown when the file of evidence records an example reads
        is missing, saying where the file goes. argument says how the
        example takes the file's path instead.
        """

        return (f"The evidence file '{file_name}' is missing, so the example "
                "cannot run. It goes in the "
                f"'{ExampleUtils.DATA_FOLDER}' folder of a clone of this "
                f"repository, beside '{file_name}.link', where the example "
                "downloads it when it can. Or give its path "
                f"{argument}.")

    @staticmethod
    def get_resource_key():
        return ExampleUtils.__get_env_variable(
            ExampleUtils.RESOURCE_KEY_ENV_VAR)

    @staticmethod
    def get_license_key():
        """!
        The licence key from the environment, or an empty string.
        """

        return ExampleUtils.__get_env_variable(
            ExampleUtils.LICENSE_KEY_ENV_VAR)

    @staticmethod
    def get_missing_resource_key_message():
        """!
        The message shown when no resource key is set, naming the variable
        that was wanted rather than leaving the reader to guess.
        """

        return (f"No resource key found. Set the environment variable "
                f"'{ExampleUtils.RESOURCE_KEY_ENV_VAR}'. Create a resource key for free at "
                "https://51degrees.com/configure?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-example_utils.py&utm_term=resource-key-required")

    @staticmethod
    def get_data_file_path():
        return ExampleUtils.__get_env_variable(
            ExampleUtils.DD_PATH_ENV_VAR)

    @staticmethod
    def get_cloud_endpoint():
        return ExampleUtils.__get_env_variable(
            ExampleUtils.CLOUD_ENDPOINT_ENV_VAR)

    @staticmethod
    def __get_env_variable(name):
        """!
        The value of the environment variable name, or an empty string.
        """

        return os.environ.get(name) or ""

    # The key an evidence record gives its User-Agent under.
    USER_AGENT_KEY = "header.user-agent:"

    @staticmethod
    def read_user_agents(evidence_file):
        """!
        The User-Agent of each record of a YAML evidence file that has one,
        in the order of the file. A record gives its User-Agent on a line
        of its own, and quotes around the whole value are taken off.
        """

        key = ExampleUtils.USER_AGENT_KEY
        user_agents = []
        with open(evidence_file, encoding="utf-8") as file:
            for line in file:
                if line[:len(key)].lower() != key:
                    continue
                value = line[len(key):].strip()
                if len(value) > 1 and value[0] == value[-1] \
                        and value[0] in "'\"":
                    value = value[1:-1]
                if value:
                    user_agents.append(value)
        return user_agents

    # Find the specified file. A path to a file that exists is returned as
    # it is. Next, the data repository's folder is checked in the working
    # directory and in each directory above it, and a file the data
    # repository links to is downloaded there when it is missing. Otherwise
    # the working directory is searched for a file with the same name, then
    # each parent directory in turn. None is returned when nothing is found.
    @staticmethod
    def find_file(file_name):
        path = Path(file_name).absolute()
        if path.is_file():
            return str(path.resolve())

        # The data repository's copy is preferred to a file with the same
        # name elsewhere in the tree, which may be out of date or a Git LFS
        # pointer.
        current = Path(os.getcwd()).absolute()
        for root in [current, *current.parents]:
            candidate = root / ExampleUtils.DATA_FOLDER / path.name
            if candidate.is_file():
                return str(candidate)
            if candidate.with_name(candidate.name + ".link").is_file():
                return ExampleUtils.__download(str(candidate))

        stop_event = Event()
        result = [None]
        # Start the file system search as a separate task.
        search_task = Thread(target=ExampleUtils.__find_file, args=(file_name, stop_event, result))
        # Wait for either the search or a timeout task to complete.
        search_task.start()
        search_task.join(ExampleUtils.FIND_FILES_TIMEOUT_S)
        if search_task.is_alive():
            stop_event.set()

        # If search has not got a result then return null.
        return result[0]

    @staticmethod
    def __find_file(file_name, stop_event, result, search_dir=None):
        # Get the absolute path of the file to search for
        _file = Path(file_name).absolute().resolve()

        # Check if the file exists
        # If it does, set the result and return
        if _file.is_file():
            result[0] = str(_file)
            return

        # If this is the first iteration - then set
        # the search directory to the current working directory
        if search_dir is None:
            search_dir = Path(os.getcwd()).absolute()

        # Search the current directory and every folder below it. The stop
        # event is checked in each folder, so the search ends soon after it
        # times out, and a folder that cannot be read, such as one under
        # /proc, is skipped.
        for folder, _, names in os.walk(search_dir):
            if stop_event.is_set():
                return
            if _file.name in names:
                result[0] = str(Path(folder, _file.name).absolute())
                return

        # If the file is not found in the current directory
        # then move to the parent directory and repeat the process
        # unless the stop event is set
        # or the parent directory is the same as the current directory
        # (i.e. the root directory)
        if search_dir.parent != search_dir and not stop_event.is_set():
            ExampleUtils.__find_file(file_name, stop_event, result, search_dir.parent)

    # Download a file the data repository links to, by running the data
    # repository's own script for that file, and return its path, or None
    # when it could not be downloaded. The data repository is the folder
    # above the one that holds the file's .link.
    @staticmethod
    def __download(path):
        name = os.path.basename(path)
        data = os.path.dirname(os.path.dirname(path))
        in_actions = os.environ.get("GITHUB_ACTIONS") == "true"
        environment = None
        if os.name == "nt":
            # PowerShell 7 when it is on the path, otherwise Windows
            # PowerShell, which, started from PowerShell 7, inherits its
            # module path and then cannot load its own commands.
            power_shell = "pwsh" if shutil.which("pwsh") else "powershell"
            command = [
                power_shell, "-NoProfile", "-ExecutionPolicy", "Bypass",
                "-File", os.path.join(data, "get-data-files.ps1"), name]
            if not in_actions:
                command += ["-Source", ExampleUtils.DOWNLOAD_SOURCE]
            if power_shell == "powershell":
                environment = dict(os.environ)
                environment.pop("PSModulePath", None)
            text = subprocess.list2cmdline(command)
        else:
            command = ["sh", os.path.join(data, "get-data-files.sh")]
            if not in_actions:
                command += ["-s", ExampleUtils.DOWNLOAD_SOURCE]
            command.append(name)
            text = shlex.join(command)

        # Flushed first, because the script writes to the same output.
        print(f"{name} is missing, so it is being downloaded by running\n"
              f"{text}", flush=True)
        try:
            subprocess.run(command, check=False, env=environment)
        except OSError:
            pass
        if os.path.isfile(path):
            return path
        print(f"{name} could not be downloaded. Run this command to try "
              f"again.\n{text}")
        return None

    @staticmethod
    def get_data_file_date(engine):
        date = engine.engine.getPublishedTime()
        return datetime(date.getYear(), date.getMonth(), date.getDay())

    @staticmethod
    def data_file_is_old(engine):
        data_file_date = ExampleUtils.get_data_file_date(engine)
        return datetime.now() > data_file_date + timedelta(days = ExampleUtils.DATA_FILE_AGE_WARNING)

    @staticmethod
    def get_data_file_tier(engine):
        return engine.engine.getProduct()

    @staticmethod
    def usable_processors():
        """!
        The processors this process may run on, which an affinity mask or a
        container can make fewer than the machine has, or the machine's
        count where the platform cannot say.
        """
        if hasattr(os, "sched_getaffinity"):
            return len(os.sched_getaffinity(0))
        return os.cpu_count() or 1

    @staticmethod
    def describe_data_file(engine):
        """!
        The tier, publish date and full path of the data file the engine
        loaded, read from the loaded data set rather than from the path the
        engine was given, in the words the C examples use.
        """
        native = engine.engine
        published = native.getPublishedTime()
        return (f"Using a {native.getProduct()} data file created "
                f"{published.getYear():04d}-{published.getMonth():02d}-"
                f"{published.getDay():02d} from location "
                f"{os.path.abspath(native.getDataFilePath())}")

    @staticmethod
    def is_lite_data_file(engine):
        """!
        True when the engine uses the free Lite data file.
        """
        return ExampleUtils.get_data_file_tier(engine) == "Lite"

    @staticmethod
    def has_property(engine, name):
        """!
        True when the engine's data file has the property. The Lite data
        file leaves out the properties only the Enterprise data file has,
        such as HardwareVendor, HardwareName and DeviceType. The data
        file's own list is read, because the engine's properties are only
        those it was built to give.
        """
        properties = engine.engine.getMetaData().getProperties()
        name = name.lower()
        for index in range(properties.getSize()):
            if properties.getByIndex(index).getName().lower() == name:
                return True
        return False

    @staticmethod
    def get_enterprise_value(engine, device, property):
        """!
        Format a property for display, or say that it needs the Enterprise
        data file when the engine's data file does not have it. The value
        is only read when the data file has the property.
        """
        if not ExampleUtils.has_property(engine, property):
            return ExampleUtils.NEEDS_ENTERPRISE
        return ExampleUtils.get_human_readable(device, property)

    @staticmethod
    def get_enterprise_note(contact_us):
        """!
        Where to ask for a copy of the Enterprise data file, written after an
        example has shown properties that the data file in use does not
        have. The link is tagged with the example's file, so that an enquiry
        can be traced to the example.
        """
        return ("Some of these properties need the Enterprise data file. "
                f"Contact us for a copy at {contact_us}")

    @staticmethod
    def get_enterprise_offer(contact_us):
        """!
        What the Enterprise data file adds and where to ask for a copy,
        written after an example that shows no properties has run on the
        free Lite data file.
        """
        return ("This example used the free Lite data file. The Enterprise "
                "data file adds many more properties, such as "
                "HardwareVendor, HardwareName and DeviceType. Contact us for "
                f"a copy at {contact_us}")

    @staticmethod
    def print_find_out_more(links, output=print):
        """!
        Write the "Find out more" section that an example ends with, a line
        of "=" and then each label with its link. links is a list of label
        and link pairs, and output takes one string, as print does.
        """
        message = ["=" * 79, "Find out more:"]
        for label, url in links:
            message.append(f"\t{label}: {url}")
        output("\n".join(message) + "\n")

    @staticmethod
    def check_data_file(pipeline, logger):
        """!
        Log the data file in use, and a warning if it is old. An example run
        on the free Lite data file says what the Enterprise data file adds
        in its own output.
        """
        # Get the 'engine' element within the pipeline that
        # performs device detection. We can use this to get
        # details about the data file as well as meta-data
        # describing things such as the available properties.
        engine = pipeline.get_element("device")

        if engine != None:
            data_file_date = ExampleUtils.get_data_file_date(engine)

            logger.log("info",
                "Using a " +
                f"'{ExampleUtils.get_data_file_tier(engine)}' data file created " +
                f"'{data_file_date}' from location " +
                f"'{engine.data_file_path}'")

        if ExampleUtils.data_file_is_old(engine):
            logger.log("warning",
                "This example is using a data file " +
                f"that is more than '{ExampleUtils.DATA_FILE_AGE_WARNING}' days " +
                "old. A more recent data file may be needed to " +
                "correctly detect the latest devices, browsers, " +
                "etc. Get the latest lite data file by running " +
                "cxx/data/get-data-files.sh -u 51Degrees-LiteV4.1.hash, " +
                "or cxx/data/get-data-files.ps1 51Degrees-LiteV4.1.hash " +
                "-Update on Windows. " +
                "Contact us about the Enterprise data file, which " +
                "includes automatic updates, at " +
                "https://51degrees.com/contact-us?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-example_utils.py&utm_term=data-file-age-warning")
