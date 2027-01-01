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

from collections.abc import Mapping

from .elementdata import _FlowDataDict, _own_attribute
from .messages import Messages

# The key the web integration gives the web request itself. The usage sharing
# element reads what it shares from it, and the agent signature element reads
# the request line. It is not evidence, so filter() always sets it aside,
# whatever the elements' filters accept.
HTTP_REQUEST_KEY = "server.http-request"

# The parts of the request line, which the web integration gives on the web
# request alone. filter() adds the ones an element accepts.
REQUEST_LINE_KEYS = (
    "server.request-method", "server.request-path", "server.request-query")

# The attributes that hold Evidence values.
_VALUES = ("evidence", "unaccepted")


class Evidence:
    def __init__(self, flowdata):
        """!
        Constructor for Evidence container on a FlowData

        @type flowdata: FlowData
        @param flowdata: Parent FlowData
        """
        self.flowdata = flowdata
        self.evidence = {}
        # Each key in lower case to the key as first added, because keys
        # ignore letter case.
        self.keys = {}
        self.evidence_filtered = False
        self.unaccepted = {}

    def __setattr__(self, name, value):

        """!
        Set an attribute. The Evidence values, and the values filter() sets
        aside, are kept in dicts that refuse writes once the FlowData has
        finished processing, and neither can be replaced then.

        @raise Exception: when one of them is replaced once the FlowData
        has finished processing
        """

        if name in _VALUES:
            flowdata = _own_attribute(self, "flowdata")
            if _own_attribute(self, name) is not None and \
                    _own_attribute(flowdata, "processed"):
                raise Exception(Messages.FLOW_DATA_FINISHED.format("Evidence"))
            value = _FlowDataDict(flowdata, "Evidence", value)
        object.__setattr__(self, name, value)

    def add(self, key, value):
        """!
        Add a single piece of evidence by its element and value

        @type key: string
        @param key: a flowElement's datakey

        @type value: mixed
        @param value: a piece of evidence
        @raise Exception: once the FlowData has finished processing
        """

        if self.flowdata.processed:
            raise Exception(Messages.FLOW_DATA_FINISHED.format("Evidence"))

        folded = str(key).lower()
        if folded in self.keys:
            key = self.keys[folded]
        else:
            self.keys[folded] = key
        self.evidence[key] = value

    def add_from_dict(self, evidence_dictionary):
        """!
        Helper function to set multiple pieces of evidence from a dict

        @type evidence_dictionary: dict
        @param evidence_dictionary: Dict of evidence
        @raise Exception: once the FlowData has finished processing
        @raise TypeError: where evidence_dictionary is not a dict
        """

        if self.flowdata.processed:
            raise Exception(Messages.FLOW_DATA_FINISHED.format("Evidence"))

        if not isinstance(evidence_dictionary, dict):
            raise TypeError("Must pass valid dictionary.")

        for key, value in evidence_dictionary.items():
            self.add(key, value)

    def get(self, key):
        """!
        Get a piece of evidence by key

        @type key: string
        @param key: A FlowElement's datakey

        @rtype: dict
        @return: A piece of evidence
        """

        found = self.keys.get(str(key).lower())
        if found is not None and found in self.evidence:

            return self.evidence[found]

        else:

            return

    def get_all(self):
        """!
        Get all evidence

        @rtype: dict
        @return: Returns everything in this Evidence.evidence
        """

        return self.evidence

    def get_unaccepted(self):
        """!
        The evidence filter() set aside, being the keys no FlowElement in
        the pipeline accepts or keeps and the web request itself. The usage
        sharing element accepts no evidence, and shares what it finds here
        and in get_all().

        @rtype: dict
        @return: The evidence set aside, empty until filter() runs
        """

        return self.unaccepted

    def filter(self) -> None:
        """!
        Filter evidence using the Pipeline's evidence key filter, which is
        built once with the Pipeline and asks each FlowElement's
        `filter_evidence_key` when a key is checked. The keys that do not
        pass, and that no FlowElement keeps with `keeps_evidence_key`, go to
        get_unaccepted(), and so does the web request under HTTP_REQUEST_KEY.
        The parts of its request line that a FlowElement accepts are added.
        """

        if self.evidence_filtered:
            return

        accepted = self.flowdata.pipeline.get_evidence_key_filter()
        keeps = self.flowdata.pipeline.keeps_evidence_key

        # Loop over a copy of the keys, as keys are removed on the way.
        for key in list(self.evidence):
            if str(key).lower() == HTTP_REQUEST_KEY or \
                    not (accepted.filter_evidence_key(key) or
                         keeps(key)):
                self.unaccepted[key] = self.evidence.pop(key)
                del self.keys[str(key).lower()]

        self._add_request_line(accepted)

        self.evidence_filtered = True

    def _add_request_line(self, accepted):

        # Only the parts an element accepts are added, so a Pipeline with no
        # such element carries no new values. None is added where the web
        # request lacks one, as a web integration gives all three or none, or
        # where the caller added one, so the parts never come from two places.
        web_request = next(
            (value for key, value in self.unaccepted.items()
             if str(key).lower() == HTTP_REQUEST_KEY), None)
        if not isinstance(web_request, Mapping) or any(
                key in self.keys or web_request.get(key) is None
                for key in REQUEST_LINE_KEYS):
            return
        for key in REQUEST_LINE_KEYS:
            if accepted.filter_evidence_key(key):
                self.add(key, web_request[key])
