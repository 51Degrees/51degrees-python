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

## @example onpremise/datafileupdate_console.py
#
# This example illustrates various parameters that can be adjusted when using the on-premise
# device detection engine, and controls when a new data file is sought and when it is loaded by
# the device detection software.
#
# Four main aspects are demonstrated:
# - Update on Start-Up
# - Filesystem Watcher
# - Daily auto-update
# - Programmatic update, which the application asks for itself
#
# ## License Key
# Updating the data file needs a 51Degrees licence key for the Enterprise data file.
# Without one, the example shows the free Lite data file and says where to ask for a key.
# Contact us for a key at https://51degrees.com/contact-us?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-onpremise-datafileupdate_console.py&utm_term=top
#
# # Data Files
# You can find out more about data files, licenses etc. at our [FAQ page](https://51degrees.com/resources/faqs?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-onpremise-datafileupdate_console.py&utm_term=top)
#
# ## Enterprise Data File
# Enterprise (fully-featured) data files are typically released by 51Degrees four days a week
# (Mon-Thu) and on-premise deployments can fetch and download those files automatically. Equally,
# customers may choose to download the files themselves and move them into place to be detected
# by the 51Degrees filesystem watcher.
#
# ### Manual Download
# If you prefer to download files yourself, you may do so here:
# ```
# https://distributor.51degrees.com/api/v2/download?LicenseKeys=<your_license_key>&Type=27&Download=True&Product=22
# ```
#
# ## Lite Data File
# Lite data files (free-to-use, with a small number of Properties, no
# license key required) are created roughly
# once a month and cannot be updated using auto-update, they may be downloaded with the
# scripts in the [data](https://github.com/51Degrees/data) repository on GitHub.
#
# # Update on Start-Up
# You can configure the pipeline builder to download an Enterprise data file on start-up.
# ## Pre-Requisites
# - a license key
# - a file location for the download
#      - this may be an existing file - which will be overwritten
#      - or if it does not exist must end in ".hash" and must be in an existing directory
# ## Configuration
# - the pipeline must be configured to use a temp file
# ``` {py}
#      create_temp_data_copy = True,
# ```
# - a DataFileUpdateService must be supplied
# ``` {py}
#      update_event = UpdateEvent()
#      update_service = DataFileUpdateService()
#      update_service.on_complete(lambda status, file: update_event.set(status))
#  ...
#      data_file_update_service = update_service,
# ```
# - update on start-up must be specified, which will cause pipeline creation to block until a
# file is downloaded
# ``` {py}
#      update_on_start = True,
# ```
#
# # File System Watcher
# You can configure the pipeline builder to watch for changes to the currently loaded device
# detection data file, and to replace the data currently in use with the new file when the new
# file was published later. This is useful, for example, if you wish to download and update the
# device detection file "manually" -
# i.e. you would download it then drop it into place with the same path as the currently loaded
# file. That location is checked every 10 seconds. polling_interval has no effect on it, as it only
# sets how often the distributor is asked for an update.
#
# ## Pre-Requisites
# - no license key is needed, as nothing is downloaded
# - the file location of the existing file
# ## Configuration
# - the pipeline must be configured to use a temp file
# ``` {py}
#      create_temp_data_copy = True,
# ```
# - a DataFileUpdateService must be supplied
# ``` {py}
#      update_event = UpdateEvent()
#      update_service = DataFileUpdateService()
#      update_service.on_complete(lambda status, file: update_event.set(status))
#  ...
#      data_file_update_service = update_service,
# ```
# - the file system watcher must be on
# ``` {py}
#      file_system_watcher = True,
# ```
#
# ## Daily auto-update
# Enterprise data files are usually created four times a week. Each data file contains a date
# for when the next data file is expected. You can configure the pipeline so that it starts
# looking for a newer data file after that time, by connecting to the 51Degrees distributor to
# see if an update is available. If one is, then it is downloaded and will replace the existing
# device detection file, which is currently in use.
#
# ## Pre-Requisites
# - a license key
# - the file location of the existing file
# ## Configuration
# - the pipeline must be configured to use a temp file
# ``` {py}
#      create_temp_data_copy = True,
# ```
# - a DataFileUpdateService must be supplied
# ``` {py}
#      update_event = UpdateEvent()
#      update_service = DataFileUpdateService()
#      update_service.on_complete(lambda status, file: update_event.set(status))
#  ...
#      data_file_update_service = update_service,
# ```
# - Set the frequency in minutes that the pipeline should check for updates to data files.
# A recommended polling interval in a production environment is around 30 minutes.
# ``` {py}
#      polling_interval = 30,
# ```
# - Set the max amount of time in seconds that should be added to the polling interval. This is
# useful in datacenter applications where multiple instances may be polling for  updates at the
# same time. A recommended ammount in production  environments is 600 seconds.
# ``` {py}
#      update_time_maximum_randomisation = (10*60),
# ```
#
# ## Programmatic update
# An application that gets a new data file itself, rather than letting the
# pipeline download one, hands the new data to the data file update service,
# which writes it where the engine reads its data and refreshes the engine
# from it. No licence key is needed, as nothing is downloaded.
# ## Pre-Requisites
# - the new data, as bytes
# ## Configuration
# - update polling, the update on start-up and the file system watcher are
# all off, so that only the application's own call updates the engine
# ``` {py}
#      auto_update = False,
#      update_on_start = False,
#      file_system_watcher = False,
# ```
# - a DataFileUpdateService must be supplied, and the application keeps it to
# ask for the update
# ``` {py}
#      update_service = DataFileUpdateService()
#  ...
#      data_file_update_service = update_service,
# ```
# - the application asks for the update with the engine's data file
# ``` {py}
#      update_service.update_from_memory(engine.data_file, data)
# ```
#
# # Location
# This example is available in full on [GitHub](https://github.com/51Degrees/51degrees-python/blob/main/device-detection/fiftyone_devicedetection_examples/src/fiftyone_devicedetection_examples/onpremise/datafileupdate_console.py).
#
# @include{doc} example-require-licensekey.txt
#
# # Required PyPi Dependencies:
# - [fiftyone_devicedetection](https://pypi.org/project/fiftyone-devicedetection/)
#

import os
import shutil
import sys
import tempfile
import threading
from datetime import datetime

from fiftyone_devicedetection.devicedetection_pipelinebuilder import DeviceDetectionPipelineBuilder
from fiftyone_devicedetection_examples.example_utils import ExampleUtils
from fiftyone_pipeline_core.logger import Logger
from fiftyone_devicedetection_shared.example_constants import ENTERPRISE_DATAFILE_NAME
from fiftyone_devicedetection_shared.example_constants import LITE_DATAFILE_NAME
from fiftyone_pipeline_engines.datafile_update_service import DataFileUpdateService
from fiftyone_pipeline_engines.datafile_update_service import UpdateStatus

# The environment variable checked for the licence key when none is given
# on the command line.
UPDATE_EXAMPLE_LICENSE_KEY_VARIABLE = ExampleUtils.LICENSE_KEY_ENV_VAR
# Where to ask for a licence key and a copy of the Enterprise data file, tagged with this
# example.
CONTACT_US = "https://51degrees.com/contact-us?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-onpremise-datafileupdate_console.py&utm_term=licence-key"
DEFAULT_DATA_FILENAME = os.path.expanduser("~") + os.path.sep +  ENTERPRISE_DATAFILE_NAME
# The product asked of the 51Degrees distributor when none is given as the
# third command line argument. It is None, so no product is named and the
# distributor serves the product the license key holds. A license key that
# holds several products needs the one wanted to be given, such as
# V4Enterprise for the Enterprise data file or V4TAC for the TAC data file.
DATA_UPDATE_PRODUCT_TYPE = None

# Where to go next, printed when the example ends.
FIND_OUT_MORE = [
	("Device detection",
	 "https://51degrees.com/device-detection?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-onpremise-datafileupdate_console.py&utm_term=find-out-more-device-detection"),
	("Enterprise data file",
	 "https://51degrees.com/contact-us?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-onpremise-datafileupdate_console.py&utm_term=find-out-more-enterprise-data-file"),
	("Device detection for Python",
	 "https://github.com/51Degrees/51degrees-python/tree/main/device-detection"),
	("Device detection engine",
	 "https://github.com/51Degrees/51degrees-cxx"),
]


class UpdateEvent(threading.Event):
	def __init__(self):
		self.status = None
		super().__init__()

	def set(self, status):
		super().set()
		self.status = status

	def clear(self):
		self.status = None
		super().clear()

class DataFileUpdateConsole():
	def explain_license_key(self, data_file, output):
		# Without a licence key the example cannot download a data file, so
		# it shows the data file it would start from, the free Lite file
		# unless another is given, and says what an update needs.
		if not data_file:
			data_file = ExampleUtils.find_file(LITE_DATAFILE_NAME)
		if data_file and os.path.isfile(data_file):
			pipeline = DeviceDetectionPipelineBuilder(
				data_file_path = data_file,
				performance_profile = "LowMemory",
				usage_sharing = False,
				auto_update = False,
				licence_keys = "").build()
			with pipeline:
				engine = pipeline.get_element("device")
				output(f"The data file in use is the "
					f"'{ExampleUtils.get_data_file_tier(engine)}' file published on "
					f"{ExampleUtils.get_data_file_date(engine):%Y-%m-%d}, at "
					f"'{data_file}'.")
		output("")
		output("Updating the data file downloads the Enterprise data file, "
			"which needs a licence key. Give the key as the first command line "
			f"argument, or in the environment variable "
			f"'{UPDATE_EXAMPLE_LICENSE_KEY_VARIABLE}'. Contact us for a key and a "
			f"copy at {CONTACT_US}")

	def update_programmatically(self, data_file, output):
		# An update the application asks for itself, which needs no licence
		# key because the application already has the new data. The data
		# file update service writes that data where the engine reads its
		# own, then refreshes the engine from it.
		if not data_file:
			data_file = ExampleUtils.find_file(LITE_DATAFILE_NAME)
		if not data_file or not os.path.isfile(data_file):
			return
		# The engine is built from a copy, so the update replaces the copy
		# and leaves the file this example was given as it was.
		directory = tempfile.mkdtemp(prefix="51Degrees-DataFileUpdate-")
		location = os.path.join(directory, os.path.basename(data_file))
		shutil.copy(data_file, location)
		try:
			update_service = DataFileUpdateService()
			pipeline = DeviceDetectionPipelineBuilder(
				data_file_path = location,
				performance_profile = "LowMemory",
				usage_sharing = False,
				# The application asks for each update itself, so update
				# polling, the update on start-up and the file system
				# watcher are all off.
				data_file_update_service = update_service,
				auto_update = False,
				update_on_start = False,
				file_system_watcher = False,
				licence_keys = "").build()
			# The pipeline is closed at the end of the with block, which
			# releases the native data it holds.
			with pipeline:
				engine = pipeline.get_element("device")
				output("")
				output("A programmatic update needs no licence key when the "
					"application has the new data itself. The engine reads "
					f"its data from '{location}'.")
				# The new data the application has. Here it is the same
				# file again, read now.
				with open(data_file, "rb") as new_data:
					data = new_data.read()
				status = update_service.update_from_memory(
					engine.data_file, data)
				output("The update this example asked for gave the status "
					f"{status}, and the data file in use is now the "
					f"'{ExampleUtils.get_data_file_tier(engine)}' file "
					"published on "
					f"{ExampleUtils.get_data_file_date(engine):%Y-%m-%d}.")
		finally:
			shutil.rmtree(directory, ignore_errors=True)

	def run(self, data_file, license_key, interactive, logger, output, product = None):
		logger.log("info", "Starting example")

		# try to find a license key
		if not license_key:
			license_key = ExampleUtils.get_license_key()

		if not license_key:
			self.explain_license_key(data_file, output)
			self.update_programmatically(data_file, output)
			return

		# work out where the downloaded file will be put, directory must exist
		if (data_file != None):
			try:
				data_file = ExampleUtils.find_file(data_file)
			except:
				if (os.path.exists(os.path.dirname(data_file)) == False):
					logger.log("error",
						"The directory must exist when specifying a location for a new "
						f"file to be downloaded. Path specified was '{data_file}'")
				raise Exception("Directory for new file must exist")
			logger.log("warning",
				f"File {data_file} not found, a file will be downloaded to that location on "
				"start-up")

		# no filename specified use the default
		if (data_file == None):
			data_file = os.path.realpath(DEFAULT_DATA_FILENAME)
			logger.log("warning",
				f"No filename specified. Using default '{data_file}' which will be downloaded to "
				"that location on start-up, if it does not exist already")

		copy_data_file_name = data_file + ".bak"
		if (os.path.exists(data_file)):
			# let's check this file out
			pipeline = DeviceDetectionPipelineBuilder(
				data_file_path = data_file,
				performance_profile = "LowMemory",
				usage_sharing = False,
				auto_update = False,
				licence_keys = "").add_logger(logger).build()

			# The pipeline is closed at the end of the with block, which
			# releases the native data it holds before the file is replaced.
			with pipeline:
				# and output the results
				ExampleUtils.check_data_file(pipeline, logger)
				if (ExampleUtils.get_data_file_tier(pipeline.get_element("device")) == "Lite"):
					logger.log("error",
						"Will not download an 'Enterprise' data file over the top of "
						"a 'Lite' data file, please supply another location.")
					raise Exception("File supplied has wrong data tier")
				logger.log("info", "Existing data file will be replaced with downloaded data file")
				logger.log("info", f"Existing data file will be copied to {copy_data_file_name}")

		# do we really want to do this
		if (interactive):
			output("Please note - this example will use available downloads "
				"in your licensed allocation.")
			user_input = input("Do you wish to continue with this example (y)? ")
			if (user_input == None or user_input == "" or user_input.startswith("y") == False):
				logger.log("info", "Stopping example without download")
				return

		logger.log("info", "Checking file exists")
		if os.path.exists(data_file):
			logger.log("info", f"Existing data file copied to {copy_data_file_name}")
			shutil.copy(data_file, copy_data_file_name)

		logger.log("info",
			"Creating pipeline and initiating update on start-up - please wait for that "
			"to complete")

		update_event = UpdateEvent()
		update_service = DataFileUpdateService()
		update_service.on_complete(lambda status, file: update_event.set(status))

		# Build the device detection pipeline  and pass in the desired settings to configure
		# automatic updates.
		pipeline = DeviceDetectionPipelineBuilder(
			# specify the filename for the data file. When using update on start-up
			# the file need not exist, but the directory it is in must exist.
			# A file that is present is overwritten by a download published
			# later. Because the file may be
			# overwritten the pipeline must be configured to copy the supplied
			# file to a temporary file (create_temp_data_copy parameter == True).
			data_file_path = data_file,
			create_temp_data_copy = True,
			# pass in the update listener which has been configured
			# to notify when update complete
			data_file_update_service = update_service,
			# For automatic updates to work you will need to provide a license key.
			# Contact us for a licence key at https://51degrees.com/contact-us?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-onpremise-datafileupdate_console.py&utm_term=run
			licence_keys = license_key,
			# Enable update on startup, the auto update system
			# will be used to check for an update before the
			# device detection engine is created. This will block
			# creation of the pipeline.
			update_on_start = True,
			# Enable automatic updates once the pipeline has started
			auto_update = True,
			# Watch the data file on disk and refresh the engine as
			# soon as a file published later is put in its place.
			file_system_watcher=True,
			# The product the 51Degrees distributor is asked for, which
			# is named only when this example is given one. With none
			# given no product is named, and the distributor serves the
			# product the license key holds.
			data_update_product_type = product if product else DATA_UPDATE_PRODUCT_TYPE,
			).add_logger(logger).build()

		# The pipeline is closed at the end of the with block, which stops
		# the automatic updates and the file system watcher, and releases
		# the native data it holds.
		with pipeline:
			# thread blocks till update checking is complete - or if there is an
			# exception we don't get this far
			update_event.wait()
			output(f"Update on start-up complete - status - {update_event.status}")

			if update_event.status == UpdateStatus.AUTO_UPDATE_SUCCESS:

				output("Modifying downloaded file to trigger a check - please wait for that"
					" to complete")

				# wait for the dataUpdateService to notify us that it has updated
				update_event.clear()

				# it's the same file, so changing its time triggers a check that
				# reports AUTO_UPDATE_NOT_NEEDED. A file put in place of the
				# existing one is loaded only when it was published later.
				now = datetime.now().timestamp()
				try:
					os.utime(data_file, (now, now))
				except:
					raise Exception("Could not modify file time, abandoning "
						"example")

				if update_event.wait(120):
					output(f"Update on file modification complete, status: {update_event.status}")
				else:
					output("Update on file modification timed out")
			elif update_event.status == UpdateStatus.AUTO_UPDATE_NOT_NEEDED:
				output("The data file is already the latest published, "
				       "so there is nothing to download")
			else:
				logger.log("error", "Auto update was not successful, abandoning example")
				error_message = f"Auto update failed: {update_event.status}"
				if update_event.status == UpdateStatus.AUTO_UPDATE_ERR_429_TOO_MANY_ATTEMPTS:
					output(error_message)
				else:
					raise Exception(error_message)

		output("Finished Example")


def main(argv):
	# Use the supplied path for the data file or find the lite
	# file that is included in the repository.
	license_key = argv[0] if len(argv) > 0 else None
	data_file = argv[1] if len(argv) > 1 else None
	# The product to ask for, which a license key that holds several
	# products needs. With none given, no product is named.
	product = argv[2] if len(argv) > 2 else None

	# Configure a logger to output to the console.
	logger = Logger(min_level="info")

	DataFileUpdateConsole().run(data_file, license_key, True, logger, print, product)

	# Printed however the example ended, whether it updated the data file,
	# had no licence key, or was stopped before the download.
	ExampleUtils.print_find_out_more(FIND_OUT_MORE)

if __name__ == "__main__":
	main(sys.argv[1:])
