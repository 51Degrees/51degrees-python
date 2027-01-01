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

from __future__ import absolute_import
from fiftyone_pipeline_engines.datafile import DataFile

import datetime
import warnings

try:
    # python2
    from urllib import unquote_plus, urlencode
    from urlparse import parse_qsl, urlsplit
except ImportError:
    # python3
    from urllib.parse import parse_qsl, unquote_plus, urlencode, urlsplit


class DeviceDetectionDataFile(DataFile):
    """!
    Extension of the DataFile class for DeviceDetection
    This helps construct the update url based on url parameters provided
    by the engine, provides methods to get the published date and
    update date of the datafile and refreshes the on premise
    engine when the datafile is updated.
    """

    def __init__(self, *args, **kwargs):
        self._data_update_use_url_formatter = kwargs.pop("data_update_use_url_formatter", None)
        super(DeviceDetectionDataFile, self).__init__(*args, **kwargs)

    def _needs_license_key(self, url):

        """!
        Whether the URL is the Distributor's update address with no License
        Key in it. That address serves nothing without one, so an update that
        an application asks for then checks the file in place.
        @returns bool
        """

        try:
            parts = urlsplit(url)
            port = 443 if parts.port is None else parts.port
        except ValueError:
            return False
        if (parts.scheme, parts.hostname, port, parts.path.lower()) != (
                "https", "distributor.51degrees.com", 443,
                "/api/v2/download"):
            return False
        return not any(
            name.lower() == "licensekeys" and value.strip()
            for name, value in parse_qsl(parts.query))

    def _needs_data_to_start(self):

        """!
        Whether the engine can't start with no data, which the native engine
        can't
        @returns bool
        """

        return True

    def get_url_formatter(self):

        """!
        Generate a url for the data file update service to call
        These parameters are passed in to the constructor of the
        Device Detection On Premise engine
        @returns string : URL, or None when there is none to download from
        """

        base_url = self.update_url_params.get("base_url")
        if not base_url:
            return None
        if not self._data_update_use_url_formatter:
            # Nothing but a configured product is added to the URL.
            product = self._product_to_add(base_url)
            return self._add_to_query(
                base_url, {"Product": product}) if product else base_url

        # A product is named only when one is configured, and then every
        # request carries it. With none configured the URL has no Product
        # parameter at all, so a license key that holds one product is
        # served that product. A product named in the base URL is a
        # configured one, and is used in place of any other.
        query_params = {
            "Type": self.update_url_params["type"],
            "licenseKeys": self.update_url_params.get("license_keys"),
            "Download": "True",
            "Product": self._product_to_add(base_url)
        }

        # Remove keys with None values
        query_params = {k: v for k, v in query_params.items() if v is not None}

        return self._add_to_query(base_url, query_params)

    def _product_to_add(self, base_url):

        """!
        The configured product, when the base URL needs it added
        @type base_url: string
        @param base_url: the data update URL the engine was given
        @returns string : name of the product, or None when none is
        configured or the base URL names one itself
        """

        query = base_url.partition("#")[0].partition("?")[2]
        if any(name.lower() == "product" for name, value in
               parse_qsl(query)):
            return None
        return self.update_url_params.get("product") or None

    @staticmethod
    def _add_to_query(base_url, query_params):

        """!
        Add parameters to a URL after those of its own query, which are
        left as they are. When a product is added, a Product parameter of
        the URL that has an empty value is taken out.
        @type base_url: string
        @param base_url: the URL to add to
        @type query_params: dict
        @param query_params: the parameters to add
        @returns string : the URL with the parameters
        """

        url, mark, fragment = base_url.partition("#")
        address, _, query = url.partition("?")
        parameters = [own for own in query.split("&") if own]
        if "Product" in query_params:
            parameters = [
                own for own in parameters
                if unquote_plus(own).lower() not in ("product", "product=")]
        parameters.append(urlencode(query_params))
        return address + "?" + "&".join(parameters) + mark + fragment

    def swig_date_to_date(self, swig_date):

        """!
        Helper function to convert the SWIG wrapper date object
        into a python date
        @returns date
        """

        return datetime.datetime.strptime(
            str(swig_date.getYear()) + "-" + str(swig_date.getMonth()) + "-" + str(swig_date.getDay()), "%Y-%m-%d")

    def get_date_published(self):

        """!
        Get the date the datafile was published
        @deprecated: Use get_published_date, which gives None when the
        engine has loaded no data. This one gives the time now, and will be
        removed in version 5.
        @returns date
        """

        warnings.warn(
            "get_date_published is deprecated and will be removed in version "
            "5. Use get_published_date, which gives None when the engine has "
            "loaded no data.", DeprecationWarning, stacklevel=2)
        published = self._published_time()
        return datetime.datetime.now() if published is None else published

    def get_published_date(self):

        """!
        Get the date the data in use was published
        @returns date, or None when the engine has loaded no data
        """

        older = self.get_date_published
        if getattr(older, "__func__", None) is not \
                DeviceDetectionDataFile.get_date_published:
            return older()
        return self._published_time()

    def _published_time(self):

        """!
        The date in the data the engine has loaded, or None when it has none
        """

        engine = getattr(self.flow_element, "engine", None)
        if engine is None:
            return None
        return self.swig_date_to_date(engine.getPublishedTime())

    def get_next_update(self):

        """!
        Get the date of the next datafile update
        @returns date
        """

        if self.flow_element.engine:
            return self.swig_date_to_date(self.flow_element.engine.getUpdateAvailableTime())
        else:
            return datetime.datetime.now()

    # The Distributor's name for a Device Detection product is this, then
    # the tier of its data file, as in V4TAC for the TAC data file and
    # V4Enterprise for the Enterprise one.
    PRODUCT_PREFIX = "V4"

    def get_data_update_product(self):

        """!
        Get the Distributor's name for the product the data file in use is
        of, which the data file update service asks for when the license
        key holds several products
        @returns string : name of the product, or None when none is known
        """

        # Once the engine has loaded the data file, the product is the one
        # the engine has. Before that, at start-up or after the engine is
        # closed, it is read from the header of the data file at the
        # configured location, without loading the file.
        engine = getattr(self.flow_element, "engine", None)
        if engine is None:
            return self.product_from_file()
        tier = engine.getProduct()
        if not tier:
            return None
        if tier.upper().startswith(self.PRODUCT_PREFIX):
            return tier
        return self.PRODUCT_PREFIX + tier

    def product_from_file(self):

        """!
        Read the Distributor's name for the product of the data file at the
        configured location from its header, without loading the file, as
        in V4TAC for the TAC data file.
        @returns string : name of the product, or None when there is no
        file, its header cannot be read, or the native library cannot read
        it
        """

        path = getattr(self, "path", None)
        if not path:
            return None
        try:
            from .DeviceDetectionHashEngineModule import EngineHashSwig
            read = getattr(EngineHashSwig, "getProductFromFile", None)
            if read is None:
                return None
            product = read(str(path))
        except Exception:
            return None
        return str(product) if product else None

    def refresh(self):

        """!
        Once the datafile has updated, refresh the engine
        """

        if not hasattr(self.flow_element, "engine"):
            self.flow_element.init_engine()

        if self.download == False:
            self.flow_element.engine.refreshDataFromMemory(self.data)
        else:
            # The update is written to the file the engine was built from.
            self.flow_element.engine.refreshData()

        # The new data may accept other Evidence keys, and have other
        # properties.
        self.flow_element.read_evidence_keys()
        self.flow_element.read_properties()
