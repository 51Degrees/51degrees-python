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
The messages a value with no value carries, which say why.
"""


class Messages:

    NO_VALUE_DETAIL_ABSENT = \
        "No signature headers were present in the request"
    NO_VALUE_DETAIL_NOT_SENT = "The signature did not carry this information"
    NO_VALUE_DETAIL_MALFORMED = "The signature headers could not be read"
    NO_VALUE_DETAIL_WRONG_TAG = \
        "No signature in the request was made for automated agent traffic"
    NO_VALUE_DETAIL_NO_AGENT = \
        "The signature named no agent, so there was nowhere to fetch a key " \
        "from"
    NO_VALUE_DETAIL_UNBOUND = \
        "The signature covered nothing that ties it to this request, so it " \
        "was not checked."
    NO_VALUE_DETAIL_INLINE_DIRECTORY = \
        "The agent sent its key with the request rather than publishing " \
        "it, which this element does not accept."
    NO_VALUE_DETAIL_FORWARDED = \
        "The signature was not in the request headers, so this element did " \
        "not check it."
    NO_VALUE_PURPOSE_NOT_READ = \
        "The signature was not verified so the directory was not read"
    NO_VALUE_PURPOSE_NOT_STATED = \
        "The agent does not say what its keys are for"
    NO_VALUE_NO_CARD = "No agent card available"
    IS_CRAWLER_POSITION = \
        "The agent signature element sets IsCrawler in Device Detection's " \
        "data, so it has to come after Device Detection. In this pipeline " \
        "Device Detection comes after it, so a signed request keeps the " \
        "IsCrawler value Device Detection gives it."
    REGISTRY_TYPE = \
        "The registry must be an address or a list of addresses."
    LOG_REGISTRY_IGNORED = \
        "The agent card registry at '%s' is ignored. The element reads a " \
        "registry only at an HTTPS address that carries no user " \
        "information and is globally reachable. The signature status is " \
        "unaffected."
    LOG_REGISTRY_FETCH_FAILED = \
        "The agent card registry at '%s' could not be read because %s. The " \
        "signature status is unaffected."
    LOG_CARD_FETCH_FAILED = \
        "The agent card at '%s' could not be read because %s. The " \
        "signature status is unaffected."
    LOG_REGISTRY_READ_ENDED = \
        "The read of the registry at '%s' ended early because %s."
    LOG_REGISTRY_CARDS_UNREAD = \
        "%d of the %d agent cards in the registry at '%s' could not be read."
    LOG_CARD_IGNORED = \
        "The agent card at '%s' is ignored, because the agent card at '%s' " \
        "names the same keys and was read first."
    UNKNOWN_SETTING = \
        "The agent signature element has no setting '{}'. Its settings " \
        "are {}."
    SETTINGS_WITH_CONFIGURATION = \
        "Give the agent signature element either a configuration or " \
        "settings by name, not both."
