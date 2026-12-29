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

import asyncio
import base64
import json
import logging
import os
import struct
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
import warnings
from datetime import datetime, timedelta, timezone
from unittest import mock

from owid import Crypto, Version

from fiftyone_pipeline_did import (
    DEFAULT_ENDPOINT,
    CloudVerification,
    ContextResult,
    DidArgumentError,
    DidClient,
    DidClientError,
    DidNotSupportedError,
    FactorResult,
    FodId,
    FodIdParseStatus,
    HumanConfidenceValue,
    NO_HUMAN_CONFIDENCE_REASON,
    OwidError,
    PublicKeyEntry,
    RedeemResult,
    RedeemStatus,
    SignatureReason,
    SignatureResult,
)
from fiftyone_pipeline_did import did_client
from fiftyone_pipeline_did.did_client import (
    KEY_LIST_MAX_AGE, USER_AGENT, parse_iso8601)
# The byte layout is not part of the package's public surface. These tests
# build payloads byte by byte, so they read it from the private module, as
# https://github.com/51Degrees/specifications/blob/main/did-specification/package-surface.md
# says the package's own tests may.
from fiftyone_pipeline_did import _layout
from fiftyone_pipeline_did.human_confidence_client import (
    HumanConfidenceClient)
from fiftyone_pipeline_did._layout import (
    MATCH_KEY_LENGTH,
    MATCH_KEY_OFFSET,
    PAYLOAD_LENGTH,
)

from .envelope import (
    EPOCH,
    FakeTransport,
    FixedClock,
    KeySchedule,
    context_payload,
    envelope_bytes,
    form_of,
    probabilistic_payload,
    random_payload,
    signed_envelope,
    iso_round_trip,
    signed_fod_id,
    since_of,
)
from .redirect_servers import RedirectServers
from .test_hidden_text import NEAR

RESOURCE = "AQAAAAAAAAA-resource"
LICENCE = "licence-key-value"
ENDPOINT = "https://cloud.example/api/v4/"


def run(coroutine):
    """Runs one client call to completion on a fresh event loop. The
    client's cloud-facing methods are coroutines, and these are plain
    unittest tests with no async runner, so each call is driven this way
    and an exception the call raises surfaces here, where the test
    expects it."""
    return asyncio.run(coroutine)


class FodIdBase64Tests(unittest.TestCase):
    """Section 1 of the run book: both alphabets, the URL-safe form and
    the date the envelope carries."""

    def setUp(self):
        self.crypto = Crypto.new()
        # A payload chosen so the base64 contains both + and / once
        # encoded: every three bytes of 0xFB encode to "+/v7" whatever
        # the alignment, and a 32 byte run holds several whole triples.
        payload = bytearray(probabilistic_payload())
        for i in range(MATCH_KEY_LENGTH):
            payload[MATCH_KEY_OFFSET + i] = 0xFB
        self.fod_id = signed_fod_id(self.crypto, bytes(payload))
        self.standard = self.fod_id.as_base64()
        self.assertTrue("+" in self.standard or "/" in self.standard,
                        "the fixture must exercise both alphabets")

    def test_standard_and_url_safe_forms_parse_to_the_same_envelope(self):
        url_safe = self.fod_id.as_base64_url()
        url_safe_padded = self.standard.replace("+", "-").replace("/", "_")
        self.assertNotEqual(self.standard, url_safe)
        self.assertFalse(url_safe.endswith("="))
        for form in (self.standard, url_safe, url_safe_padded,
                     self.standard.rstrip("=")):
            parsed = FodId.from_base64(form)
            self.assertEqual(self.fod_id.as_byte_array(),
                             parsed.as_byte_array(), form)

    def test_surrounding_whitespace_parses_to_the_same_value(self):
        # A value copied from a header, a form field or a text file
        # can arrive with a newline or a space around it.
        for form in (self.standard + "\n", " " + self.standard,
                     self.standard + " ",
                     " " + self.fod_id.as_base64_url() + "\n"):
            parsed = FodId.from_base64(form)
            self.assertEqual(self.fod_id.as_byte_array(),
                             parsed.as_byte_array(), repr(form))

    def test_as_base64_url_round_trips(self):
        again = FodId.from_base64(self.fod_id.as_base64_url())
        self.assertEqual(self.fod_id.as_base64_url(), again.as_base64_url())
        self.assertEqual(self.standard, again.as_base64())

    def test_helpers_invert_each_other(self):
        url_safe = FodId.to_base64_url(self.standard)
        self.assertNotIn("+", url_safe)
        self.assertNotIn("/", url_safe)
        self.assertNotIn("=", url_safe)
        self.assertEqual(self.standard, FodId.to_standard_base64(url_safe))
        self.assertEqual(self.standard,
                         FodId.to_standard_base64(self.standard))

    def test_date_is_the_envelope_field(self):
        # The envelope carries the date as a count of minutes since the
        # OWID epoch. The typed date is that count read back, so the same
        # fact is pinned through the accessor callers have.
        minutes = 3_456_789
        created = EPOCH + timedelta(minutes=minutes)
        fod_id = signed_fod_id(self.crypto, date=created)
        self.assertEqual(created, fod_id.date)
        # Read the four date bytes straight off the wire: version byte,
        # the domain and its terminator, then the little-endian minutes.
        raw = fod_id.as_byte_array()
        offset = 1 + len(fod_id.domain.encode("utf-8")) + 1
        self.assertEqual(
            minutes, struct.unpack("<I", raw[offset:offset + 4])[0])

    def test_date_of_the_epoch_is_the_epoch(self):
        self.assertEqual(EPOCH, signed_fod_id(self.crypto, date=EPOCH).date)


class ClientConstructionTests(unittest.TestCase):

    def test_resource_key_is_required(self):
        with self.assertRaises(ValueError):
            DidClient("")
        with self.assertRaises(ValueError):
            DidClient(None)

    # The name of the endpoint environment variable, written out so that
    # these tests pin the name itself.
    NEW_VARIABLE = "_51DEGREES_CLOUD_ENDPOINT"

    def setUp(self):
        # Each test starts with the variable not set, and what it sets is
        # put back afterwards.
        environment = mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop(self.NEW_VARIABLE, None)

    def test_endpoint_defaults_to_the_public_cloud(self):
        self.assertEqual(DEFAULT_ENDPOINT, DidClient(RESOURCE).endpoint)

    def test_endpoint_read_from_the_environment(self):
        os.environ[self.NEW_VARIABLE] = "https://private.example/api/v4"
        self.assertEqual("https://private.example/api/v4/",
                         DidClient(RESOURCE).endpoint)

    def test_endpoint_argument_wins_and_is_normalised(self):
        self.assertEqual(ENDPOINT, DidClient(
            RESOURCE, endpoint="https://cloud.example/api/v4").endpoint)
        self.assertEqual(ENDPOINT, DidClient(
            RESOURCE, endpoint="https://cloud.example/api/v4//").endpoint)

    def test_constant_holds_the_name(self):
        self.assertEqual(
            self.NEW_VARIABLE, did_client.CLOUD_ENDPOINT_VARIABLE)

    def test_constant_is_given_by_a_star_import(self):
        names = {}
        exec("from fiftyone_pipeline_did.did_client import *", names)
        self.assertEqual(
            self.NEW_VARIABLE, names.get("CLOUD_ENDPOINT_VARIABLE"))

    def test_one_constant_names_the_endpoint_variable(self):
        named = [name for name in vars(did_client)
                 if name.endswith("_VARIABLE")]
        self.assertEqual(["CLOUD_ENDPOINT_VARIABLE"], named)


#: The layout names the did_client module held, which it still gives with
#: a warning until they are removed.
DID_CLIENT_LAYOUT_NAMES = ("GUID_LENGTH", "HEADER_LENGTH", "MATCH_KEY_LENGTH")

#: Every name a star import of the did_client module gives other than the
#: layout names, being each name the module binds without a leading
#: underscore, imported names included. A patch release removes none.
DID_CLIENT_STAR_NAMES = (
    "annotations",
    "asyncio",
    "inspect",
    "json",
    "os",
    "re",
    "threading",
    "urllib",
    "warnings",
    "dataclass",
    "datetime",
    "timedelta",
    "timezone",
    "Enum",
    "Any",
    "Awaitable",
    "Callable",
    "Dict",
    "List",
    "Optional",
    "Tuple",
    "Union",
    "Version",
    "DATE_EPOCH",
    "FodId",
    "IdType",
    "DEFAULT_ENDPOINT",
    "CLOUD_ENDPOINT_VARIABLE",
    "KEY_LIST_MAX_AGE",
    "SUPPORTED_VERSION",
    "DEFAULT_TIMEOUT",
    "USER_AGENT",
    "ContextResult",
    "RedeemStatus",
    "HumanConfidenceValue",
    "SignatureResult",
    "FactorResult",
    "SignatureReason",
    "DidClientError",
    "DidArgumentError",
    "DidNotSupportedError",
    "PublicKeyEntry",
    "SignatureCheck",
    "CloudVerification",
    "FactorValue",
    "Transport",
    "parse_iso8601",
    "RedeemResult",
    "DidClient",
)

#: What the warning for a layout name says about the name.
NOT_SURFACE = "is not part of the package's surface"
WILL_BE_REMOVED = "will be removed"


def surface_warnings(caught):
    """The recorded warnings that say a layout name is not part of the
    package's surface."""
    return [warning for warning in caught
            if NOT_SURFACE in str(warning.message)]


class DidClientLayoutNameTests(unittest.TestCase):
    """The layout names the did_client module held. No 51Did package makes
    the offsets or the lengths public, and a patch release keeps every
    public name, so each name still reads, with a DeprecationWarning, and
    the client itself never reads one that way."""

    def setUp(self):
        schedule = KeySchedule()
        self.client = DidClient(
            RESOURCE, endpoint=ENDPOINT,
            transport=FakeTransport({"id/key/": (200, schedule.json())}))
        self.date = schedule.start(1) + timedelta(days=2)
        self.crypto = schedule.crypto(1)

    def assert_layout_warning(self, caught, name):
        """One warning was recorded for the name, a DeprecationWarning
        saying the name is not part of the surface and will be removed,
        and it points at the line in this file that read the name."""
        found = surface_warnings(caught)
        self.assertEqual(1, len(found), [str(w.message) for w in caught])
        warning = found[0]
        self.assertIs(DeprecationWarning, warning.category)
        message = str(warning.message)
        self.assertIn("fiftyone_pipeline_did.did_client." + name, message)
        self.assertIn(WILL_BE_REMOVED, message)
        self.assertEqual(
            os.path.normcase(os.path.realpath(__file__)),
            os.path.normcase(os.path.realpath(warning.filename)))

    def test_each_name_warns_and_keeps_its_value(self):
        for name in DID_CLIENT_LAYOUT_NAMES:
            with self.subTest(name=name):
                with warnings.catch_warnings(record=True) as caught:
                    warnings.simplefilter("always")
                    value = getattr(did_client, name)
                self.assertEqual(getattr(_layout, name), value)
                self.assert_layout_warning(caught, name)

    def test_a_from_import_warns_and_keeps_its_value(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            from fiftyone_pipeline_did.did_client import (
                HEADER_LENGTH as header_length)
        self.assertEqual(_layout.HEADER_LENGTH, header_length)
        self.assert_layout_warning(caught, "HEADER_LENGTH")

    def test_the_module_holds_none_of_them(self):
        # Only the private _layout module holds them, so dir(), vars() and
        # the tools that list a module's names do not offer them.
        for name in DID_CLIENT_LAYOUT_NAMES:
            with self.subTest(name=name):
                self.assertNotIn(name, vars(did_client))
                self.assertNotIn(name, dir(did_client))

    def star_import(self):
        """The names a star import of the did_client module gives, and the
        warnings recorded while it ran."""
        names = {}
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            exec("from fiftyone_pipeline_did.did_client import *", names)
        return names, caught

    def test_a_star_import_brings_none_of_them(self):
        names, caught = self.star_import()
        self.assertEqual(
            [], [name for name in DID_CLIENT_LAYOUT_NAMES if name in names])
        self.assertEqual([], surface_warnings(caught))

    def test_a_star_import_still_brings_every_other_name(self):
        names, _ = self.star_import()
        self.assertEqual(
            [], [name for name in DID_CLIENT_STAR_NAMES if name not in names])
        for name in DID_CLIENT_STAR_NAMES:
            self.assertIs(getattr(did_client, name), names[name], name)

    def test_a_name_it_never_held_is_still_missing(self):
        # The fod_id module held these and the did_client module did not,
        # so they gain no route here.
        for name in ("FLAGS_OFFSET", "SUPPORTED_PAYLOAD_VERSION",
                     "PAYLOAD_LENGTH", "NOT_A_NAME"):
            with self.subTest(name=name):
                with warnings.catch_warnings(record=True) as caught:
                    warnings.simplefilter("always")
                    with self.assertRaises(AttributeError):
                        getattr(did_client, name)
                self.assertEqual([], surface_warnings(caught))

    def test_verifying_gives_no_warning(self):
        # Before it verifies, the client checks that the payload is long
        # enough for its type, so each of these passes through that check,
        # and the last one fails it.
        cases = (
            (probabilistic_payload(), SignatureReason.VERIFIED),
            (random_payload(), SignatureReason.VERIFIED),
            (context_payload(), SignatureReason.VERIFIED),
            (bytes([0b1100_0001, 0, 0, 0, 0]), SignatureReason.LENGTH),
        )
        reasons = []
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            for payload, _ in cases:
                fod_id = signed_fod_id(
                    self.crypto, payload=payload, date=self.date)
                reasons.append(run(
                    self.client.verify_signature_detailed(fod_id)).reason)
        self.assertEqual([reason for _, reason in cases], reasons)
        self.assertEqual([], surface_warnings(caught))


class PublicKeyTests(unittest.TestCase):
    """Section 2.1: the key list, its cache and the refetch rules."""

    def setUp(self):
        self.schedule = KeySchedule()
        self.clock = FixedClock(self.schedule.start(1)
                                + timedelta(days=2))
        self.transport = FakeTransport({"id/key/": (200, self.schedule.json())})
        self.client = DidClient(RESOURCE, endpoint=ENDPOINT,
                                transport=self.transport, now=self.clock)

    def test_starts_at_is_read_and_the_list_is_sorted_oldest_first(self):
        keys = run(self.client.public_keys())
        self.assertEqual([self.schedule.start(i) for i in range(4)],
                         [k.starts_at for k in keys])
        self.assertEqual(self.schedule.crypto(0).public_key_pem(),
                         keys[0].public_key)

    def test_request_is_a_get_to_the_key_route_with_user_agent(self):
        run(self.client.public_keys())
        request = self.transport.last()
        self.assertEqual("GET", request.get_method())
        self.assertEqual(ENDPOINT + "id/key/" + RESOURCE, request.full_url)
        self.assertEqual(USER_AGENT, request.get_header("User-agent"))
        self.assertTrue(USER_AGENT.startswith("fiftyone_pipeline_did/"))

    def test_created_is_read_where_starts_at_is_absent(self):
        self.transport.answers["id/key/"] = (
            200, self.schedule.json(start_field="created"))
        keys = run(self.client.public_keys())
        self.assertEqual([self.schedule.start(i) for i in range(4)],
                         [k.starts_at for k in keys])

    def test_ends_at_is_read_where_present(self):
        schedule = KeySchedule(ends_at=True)
        self.transport.answers["id/key/"] = (200, schedule.json())
        keys = run(self.client.public_keys())
        self.assertEqual([schedule.end(i) for i in range(4)],
                         [k.ends_at for k in keys])

    def test_entries_without_ends_at_are_valid(self):
        # An older cloud sends no end.
        keys = run(self.client.public_keys())
        self.assertEqual(4, len(keys))
        self.assertEqual([None] * 4, [k.ends_at for k in keys])

    def test_a_null_ends_at_is_read_as_absent(self):
        body = json.loads(KeySchedule(ends_at=True).json())
        # The body lists the newest entry first.
        body[0]["endsAt"] = None
        self.transport.answers["id/key/"] = (200, json.dumps(body))
        keys = run(self.client.public_keys())
        self.assertIsNone(keys[-1].ends_at)
        self.assertIsNotNone(keys[0].ends_at)

    def test_an_ends_at_that_is_not_a_date_raises(self):
        body = json.loads(KeySchedule(ends_at=True).json())
        body[0]["endsAt"] = "next week"
        self.transport.answers["id/key/"] = (200, json.dumps(body))
        with self.assertRaises(DidClientError):
            run(self.client.public_keys())

    def test_an_ends_at_not_after_its_start_makes_the_answer_unreadable(
            self):
        for end in (lambda entry: entry["startsAt"],
                    lambda entry: iso_round_trip(
                        parse_iso8601(entry["startsAt"])
                        - timedelta(days=1))):
            body = json.loads(KeySchedule(ends_at=True).json())
            body[1]["endsAt"] = end(body[1])
            self.transport.answers["id/key/"] = (200, json.dumps(body))
            with self.assertRaises(DidClientError):
                run(self.client.public_keys())

    def test_an_entry_built_from_a_start_and_key_alone_has_no_end(self):
        # Code that builds an entry this way keeps working.
        entry = PublicKeyEntry(self.schedule.start(0), "a public key")
        self.assertIsNone(entry.ends_at)

    def test_second_call_is_a_cache_hit(self):
        run(self.client.public_keys())
        run(self.client.public_keys())
        self.assertEqual(1, self.transport.count("id/key/"))

    def test_key_for_a_covered_date_does_not_refetch(self):
        fod_id = signed_fod_id(self.schedule.crypto(1),
                               date=self.schedule.start(1)
                               + timedelta(days=3))
        key = run(self.client.public_key_for(fod_id))
        run(self.client.public_key_for(fod_id))
        self.assertEqual(self.schedule.start(1), key.starts_at)
        self.assertEqual(1, self.transport.count("id/key/"))

    def test_date_past_the_newest_start_fetches_at_most_once_a_minute(self):
        # The list here carries no ends, as an older cloud sends it, so it
        # covers dates up to the newest start. A date past that fetches
        # the list again from the newest start, at most once a minute, so
        # a date in a period not yet published, or a forged one, cannot
        # make every lookup call the cloud.
        run(self.client.public_keys())
        fod_id = signed_fod_id(self.schedule.crypto(3),
                               date=self.schedule.start(3)
                               + timedelta(days=1))
        self.clock.advance(timedelta(minutes=2))
        key = run(self.client.public_key_for(fod_id))
        self.assertEqual(self.schedule.start(3), key.starts_at)
        self.assertEqual(2, self.transport.count("id/key/"))
        since = since_of(self.transport.last())
        self.assertIsNotNone(since)
        self.assertEqual(self.schedule.start(3), parse_iso8601(since))
        run(self.client.public_key_for(fod_id))
        self.assertEqual(2, self.transport.count("id/key/"))
        self.clock.advance(timedelta(minutes=2))
        run(self.client.public_key_for(fod_id))
        self.assertEqual(3, self.transport.count("id/key/"))

    def test_date_past_the_newest_start_on_a_fresh_list_is_not_fetched_twice(
            self):
        # A list fetched for this very call is not fetched again, because
        # nothing newer could have been published in between.
        fod_id = signed_fod_id(self.schedule.crypto(3),
                               date=self.schedule.start(3)
                               + timedelta(days=1))
        self.assertEqual(self.schedule.start(3),
                         run(self.client.public_key_for(fod_id)).starts_at)
        self.assertEqual(1, self.transport.count("id/key/"))

    def test_date_before_the_schedule_answers_none_with_no_request(self):
        # The cloud only adds keys that start after the newest one held,
        # so no fetch could bring a key for a date before the whole list.
        run(self.client.public_keys())
        self.clock.advance(timedelta(minutes=2))
        fod_id = signed_fod_id(self.schedule.crypto(0),
                               date=self.schedule.start(0)
                               - timedelta(days=1))
        self.assertIsNone(run(self.client.public_key_for(fod_id)))
        self.assertEqual(1, self.transport.count("id/key/"))

    def test_list_older_than_a_day_is_refetched(self):
        run(self.client.public_keys())
        self.clock.advance(timedelta(hours=23))
        run(self.client.public_keys())
        self.assertEqual(1, self.transport.count("id/key/"))
        self.clock.advance(timedelta(hours=2))
        run(self.client.public_keys())
        self.assertEqual(2, self.transport.count("id/key/"))

    def test_non_200_raises_with_status_and_body(self):
        self.transport.answers["id/key/"] = (401, '{"errors":["bad key"]}')
        with self.assertRaises(DidClientError) as raised:
            run(self.client.public_keys())
        self.assertEqual(401, raised.exception.status_code)
        self.assertIn("bad key", raised.exception.body)

    def test_body_that_is_not_a_list_raises(self):
        self.transport.answers["id/key/"] = (200, '{"not":"a list"}')
        with self.assertRaises(DidClientError):
            run(self.client.public_keys())

    def test_iso_8601_forms_the_cloud_writes(self):
        self.assertEqual(
            datetime(2026, 8, 24, tzinfo=timezone.utc),
            parse_iso8601("2026-08-24T00:00:00.0000000Z"))
        self.assertEqual(
            datetime(2026, 8, 7, 9, 15, 32, tzinfo=timezone.utc),
            parse_iso8601("2026-08-07T09:15:32Z"))
        self.assertEqual(
            datetime(2026, 8, 7, 8, 15, 32, tzinfo=timezone.utc),
            parse_iso8601("2026-08-07T09:15:32+01:00"))
        with self.assertRaises(ValueError):
            parse_iso8601("yesterday")


class ConcurrentKeyFetchTests(unittest.TestCase):
    """Concurrent awaits for the key list share one fetch. The scripted
    answer yields to the event loop before answering, so the second call
    really does start while the first fetch is in flight, rather than
    finding the cache already filled."""

    def setUp(self):
        self.schedule = KeySchedule()
        self.transport = FakeTransport({"id/key/": self.slow_answer})
        self.client = DidClient(RESOURCE, endpoint=ENDPOINT,
                                transport=self.transport)

    async def slow_answer(self, request):
        await asyncio.sleep(0.01)
        return 200, self.schedule.json()

    def test_two_concurrent_key_list_requests_make_one_http_call(self):
        async def both():
            return await asyncio.gather(self.client.public_keys(),
                                        self.client.public_keys())
        first, second = asyncio.run(both())
        self.assertEqual(1, self.transport.count("id/key/"))
        self.assertEqual([self.schedule.start(i) for i in range(4)],
                         [k.starts_at for k in first])
        self.assertEqual(first, second)

    def test_concurrent_selections_past_the_newest_start_share_one_fetch(
            self):
        # Each call on its own would fetch again for a date past the
        # newest start held, unless the list was fetched for that very
        # call. A fetch that completes while a call waits is that call's
        # own, so the two share it rather than fetching in turn.
        fod_id = signed_fod_id(self.schedule.crypto(3),
                               date=self.schedule.start(3)
                               + timedelta(days=1))

        async def both():
            return await asyncio.gather(self.client.public_key_for(fod_id),
                                        self.client.public_key_for(fod_id))
        first, second = asyncio.run(both())
        self.assertEqual(1, self.transport.count("id/key/"))
        self.assertEqual(self.schedule.start(3), first.starts_at)
        self.assertEqual(first, second)

    def test_a_later_sequential_call_is_still_a_cache_hit(self):
        run(self.client.public_keys())
        run(self.client.public_keys())
        self.assertEqual(1, self.transport.count("id/key/"))


class KeyListCoverageTests(unittest.TestCase):
    """The held key list answers every date it covers offline, being the
    dates before the newest entry's end, or before its start where the
    cloud sent no end. For a date near or past that point the list is
    fetched again, from the newest start held and at most once a minute,
    and every answer is merged into the list held.

    Dates sit a long way either side of the boundary allowance, as in
    KeySelectionTests, so these tests do not record how wide it is. The
    clock moves on a few minutes before each lookup that may fetch, so
    the once a minute limit is never the reason a fetch is not made
    unless a test says so."""

    def setUp(self):
        self.schedule = KeySchedule(ends_at=True)
        self.clock = FixedClock(self.schedule.start(3) + timedelta(days=1))
        self.transport = FakeTransport({"id/key/": self.schedule.answer})
        self.client = DidClient(RESOURCE, endpoint=ENDPOINT,
                                transport=self.transport, now=self.clock)

    def use(self, schedule):
        """Answers key requests from a different schedule."""
        self.schedule = schedule
        self.transport.answers["id/key/"] = schedule.answer

    def fetches(self):
        return self.transport.count("id/key/")

    def since(self):
        """The start the latest key request asked from, or ``None`` where
        it asked for the whole list."""
        value = since_of(self.transport.last())
        return None if value is None else parse_iso8601(value)

    def verify(self, crypto, date):
        return run(self.client.verify_signature_detailed(
            signed_fod_id(crypto, date=date)))

    def test_dates_inside_the_newest_period_verify_with_no_request(self):
        # Each 51Did is dated inside the newest entry's period, which ends
        # a week after it starts, so after the first fetch every check is
        # made offline, however far past the newest start the date is.
        self.clock.now = self.schedule.start(3) + timedelta(days=6)
        for offset in (timedelta(hours=1), timedelta(days=1),
                       timedelta(days=2), timedelta(days=4),
                       timedelta(days=5, hours=12)):
            self.clock.advance(timedelta(minutes=2))
            check = self.verify(self.schedule.crypto(3),
                                self.schedule.start(3) + offset)
            self.assertEqual(SignatureReason.VERIFIED, check.reason)
        self.assertEqual(1, self.fetches())

    def test_a_date_past_the_coverage_fetches_once_from_the_newest_start(
            self):
        self.clock.now = self.schedule.end(3) - timedelta(hours=1)
        run(self.client.public_keys())
        # The next key starts where the newest one held ends, and the
        # cloud publishes it once its period starts.
        index = self.schedule.publish_next()
        self.clock.advance(timedelta(hours=2))
        check = self.verify(self.schedule.crypto(index),
                            self.schedule.start(index)
                            + timedelta(minutes=30))
        self.assertEqual(SignatureReason.VERIFIED, check.reason)
        self.assertEqual(2, self.fetches())
        self.assertEqual(self.schedule.start(3), self.since())
        self.assertEqual(
            ENDPOINT + "id/key/" + RESOURCE
            + "?datetime=2026-08-24T00%3A00%3A00Z",
            self.transport.last().full_url)
        keys = run(self.client.public_keys())
        self.assertEqual([self.schedule.start(i) for i in range(5)],
                         [key.starts_at for key in keys])
        self.assertEqual(self.schedule.end(index), keys[4].ends_at)
        self.assertEqual(2, self.fetches())

    def test_todays_shape_makes_no_request_for_a_current_date(self):
        # No ends, and keys published weeks ahead, as the cloud sends the
        # list today, so the list covers dates up to the newest start.
        self.use(KeySchedule(count=8))
        self.clock.now = self.schedule.start(2) + timedelta(days=3)
        for hours in (0, 1, 6, 24, 48):
            self.clock.advance(timedelta(minutes=2))
            check = self.verify(self.schedule.crypto(2),
                                self.clock.now - timedelta(hours=hours))
            self.assertEqual(SignatureReason.VERIFIED, check.reason)
        self.assertEqual(1, self.fetches())

    def test_dates_past_the_coverage_fetch_once_a_minute_and_find_no_key(
            self):
        run(self.client.public_keys())
        self.clock.advance(timedelta(minutes=2))
        # Signed by a key the cloud has not published and dated in a
        # period that has not started, as a forged future date would be.
        unpublished = Crypto.new()
        first = signed_fod_id(unpublished,
                              date=self.schedule.end(3) + timedelta(days=3))
        second = signed_fod_id(unpublished,
                               date=self.schedule.end(3)
                               + timedelta(days=30))
        for fod_id in (first, second):
            check = run(self.client.verify_signature_detailed(fod_id))
            self.assertFalse(check.valid)
            self.assertEqual(SignatureReason.NO_KEY, check.reason)
        self.assertIsNone(run(self.client.public_key_for(first)))
        # One fetch, from the newest start held, for the first lookup and
        # none for the others inside the same minute.
        self.assertEqual(2, self.fetches())
        self.assertEqual(self.schedule.start(3), self.since())

    def test_a_later_answer_with_an_end_replaces_the_held_entry(self):
        self.use(KeySchedule())
        run(self.client.public_keys())
        # The cloud now sends ends. A date past the newest start held
        # fetches the list again from that start.
        self.schedule.add_ends()
        self.clock.advance(timedelta(minutes=2))
        self.verify(self.schedule.crypto(3),
                    self.schedule.start(3) + timedelta(days=2))
        self.assertEqual(2, self.fetches())
        self.assertEqual(self.schedule.start(3), self.since())
        keys = run(self.client.public_keys())
        # The answer's copy of the newest entry replaced the held one. The
        # older entries were not in the answer and are kept as they were.
        self.assertEqual([self.schedule.start(i) for i in range(4)],
                         [key.starts_at for key in keys])
        self.assertEqual(self.schedule.end(3), keys[3].ends_at)
        self.assertEqual([None, None, None],
                         [key.ends_at for key in keys[:3]])
        # The list now covers the rest of the newest period.
        self.clock.advance(timedelta(minutes=2))
        self.verify(self.schedule.crypto(3),
                    self.schedule.start(3) + timedelta(days=4))
        self.assertEqual(2, self.fetches())

    def test_a_key_replaced_mid_period_is_picked_up_on_a_signature_failure(
            self):
        run(self.client.public_keys())
        # The key in force is ended early, and a replacement published
        # from that moment to the replaced key's end.
        replaced_at = self.clock.now + timedelta(hours=1)
        index = self.schedule.replace(3, replaced_at)
        self.clock.advance(timedelta(hours=3))
        dated = replaced_at + timedelta(hours=1)
        # A genuine 51Did from the replacement fails with the held key, so
        # the list is fetched once, from the newest start held, and the
        # check is made again with the merged list.
        check = self.verify(self.schedule.crypto(index), dated)
        self.assertEqual(SignatureReason.VERIFIED, check.reason)
        self.assertEqual(2, self.fetches())
        self.assertEqual(self.schedule.start(3), self.since())
        # The replaced key now ends where the replacement starts, so a
        # 51Did it signed dated after that is refused, and with the list
        # fetched inside the last minute no request is made.
        check = self.verify(self.schedule.crypto(3), dated)
        self.assertEqual(SignatureReason.SIGNATURE, check.reason)
        self.assertEqual(2, self.fetches())
        # One it signed before the replacement still verifies.
        check = self.verify(self.schedule.crypto(3),
                            replaced_at - timedelta(hours=1))
        self.assertEqual(SignatureReason.VERIFIED, check.reason)
        keys = run(self.client.public_keys())
        self.assertEqual(replaced_at, keys[3].ends_at)
        self.assertEqual(replaced_at, keys[4].starts_at)
        self.assertEqual(2, self.fetches())

    def test_a_key_ended_before_the_date_leaves_no_key_after_the_fetch(self):
        # The key in force is ended at a moment still to come, and the
        # cloud publishes no replacement before that moment. A 51Did dated
        # after it fails with the held key, and once the list is merged no
        # key held covers its date, which is answered as no key rather
        # than as a failed signature.
        run(self.client.public_keys())
        ends_at = self.clock.now + timedelta(days=2)
        self.schedule.end_early(3, ends_at)
        self.clock.advance(timedelta(minutes=2))
        check = self.verify(Crypto.new(), ends_at + timedelta(days=1))
        self.assertEqual(SignatureReason.NO_KEY, check.reason)
        self.assertEqual(2, self.fetches())

    def test_a_signature_failure_fetches_at_most_once_a_minute(self):
        run(self.client.public_keys())
        # Dated well inside the coverage, in an older period, and signed
        # by a key the cloud never published.
        forged = signed_fod_id(Crypto.new(),
                               date=self.schedule.start(2)
                               + timedelta(days=2))
        self.clock.advance(timedelta(minutes=2))
        for _ in range(2):
            check = run(self.client.verify_signature_detailed(forged))
            self.assertEqual(SignatureReason.SIGNATURE, check.reason)
            self.assertEqual(2, self.fetches())
        self.clock.advance(timedelta(minutes=2))
        run(self.client.verify_signature_detailed(forged))
        self.assertEqual(3, self.fetches())

    def test_a_signature_failure_fetches_from_the_key_in_force_at_its_date(
            self):
        # A key that is no longer the newest held is replaced part way
        # through its period. Asking from the newest start would not bring
        # the replacement, so the fetch asks from the start of the key in
        # force at the 51Did's date.
        run(self.client.public_keys())
        replaced_at = self.schedule.start(2) + timedelta(days=3)
        index = self.schedule.replace(2, replaced_at)
        check = self.verify(self.schedule.crypto(index),
                            replaced_at + timedelta(hours=1))
        self.assertEqual(SignatureReason.VERIFIED, check.reason)
        self.assertEqual(2, self.fetches())
        self.assertEqual(self.schedule.start(2), self.since())
        keys = run(self.client.public_keys())
        self.assertEqual(replaced_at, keys[2].ends_at)
        self.assertEqual(replaced_at, keys[3].starts_at)

    def test_a_list_fetched_for_the_lookup_is_not_fetched_again(self):
        # The first fetch is made for this very check, so the list cannot
        # get better by fetching again before the failure is reported.
        forged = signed_fod_id(Crypto.new(),
                               date=self.schedule.start(2)
                               + timedelta(days=2))
        check = run(self.client.verify_signature_detailed(forged))
        self.assertEqual(SignatureReason.SIGNATURE, check.reason)
        self.assertEqual(1, self.fetches())

    def test_the_first_fetch_does_not_hold_back_a_fetch_for_the_coverage(
            self):
        run(self.client.public_keys())
        later = signed_fod_id(Crypto.new(),
                              date=self.schedule.end(3) + timedelta(days=3))
        run(self.client.public_key_for(later))
        self.assertEqual(2, self.fetches())

    def test_the_daily_refresh_neither_waits_for_nor_counts_toward_the_limit(
            self):
        run(self.client.public_keys())
        later = signed_fod_id(Crypto.new(),
                              date=self.schedule.end(3) + timedelta(days=3))
        self.clock.advance(KEY_LIST_MAX_AGE - timedelta(seconds=20))
        run(self.client.public_key_for(later))
        self.assertEqual(2, self.fetches())
        # The list is now a day old. A fetch for the coverage was made
        # inside the last minute, and the whole list is fetched anyway.
        self.clock.advance(timedelta(seconds=30))
        run(self.client.public_keys())
        self.assertEqual(3, self.fetches())
        self.assertIsNone(self.since())
        run(self.client.public_key_for(later))
        self.assertEqual(3, self.fetches())
        # A minute after the last fetch for the coverage, though not after
        # the daily refresh, the next one is made.
        self.clock.advance(timedelta(seconds=40))
        run(self.client.public_key_for(later))
        self.assertEqual(4, self.fetches())

    def test_a_clock_set_back_does_not_hold_back_a_fetch(self):
        run(self.client.public_keys())
        later = signed_fod_id(Crypto.new(),
                              date=self.schedule.end(3) + timedelta(days=3))
        run(self.client.public_key_for(later))
        self.assertEqual(2, self.fetches())
        self.clock.advance(-timedelta(minutes=5))
        run(self.client.public_key_for(later))
        self.assertEqual(3, self.fetches())

    def test_an_unreadable_answer_leaves_the_keys_held_as_they_were(self):
        run(self.client.public_keys())
        # The cloud publishes the next key, but its answer also carries an
        # entry that does not end after it starts, so none of it is merged.
        index = self.schedule.publish_next()
        body = json.loads(self.schedule.json())
        body[-1]["endsAt"] = body[-1]["startsAt"]
        self.transport.answers["id/key/"] = (200, json.dumps(body))
        with self.assertRaises(DidClientError):
            run(self.client.public_key_for(signed_fod_id(
                self.schedule.crypto(index),
                date=self.schedule.start(index) + timedelta(hours=1))))
        keys = run(self.client.public_keys())
        self.assertEqual([self.schedule.start(i) for i in range(4)],
                         [key.starts_at for key in keys])

    def test_a_failed_fetch_raises_and_is_not_retried_inside_the_minute(
            self):
        run(self.client.public_keys())
        self.transport.answers["id/key/"] = urllib.error.URLError(
            "no route to host")
        self.clock.advance(timedelta(minutes=2))
        later = signed_fod_id(Crypto.new(),
                              date=self.schedule.end(3) + timedelta(days=3))
        with self.assertRaises(OSError):
            run(self.client.verify_signature(later))
        # The attempt counts toward the limit, so a cloud that cannot be
        # reached is not called on every lookup, and the held list answers
        # in the meantime.
        check = run(self.client.verify_signature_detailed(later))
        self.assertEqual(SignatureReason.NO_KEY, check.reason)
        self.assertEqual(2, self.fetches())

    def test_the_daily_refresh_asks_for_the_whole_list(self):
        run(self.client.public_keys())
        self.assertIsNone(self.since())
        # A fetch for a date past the coverage asks only from the newest
        # start, and does not put off the daily refresh of the whole list,
        # which bounds how long a replaced key is trusted offline.
        self.clock.advance(timedelta(hours=12))
        run(self.client.public_key_for(signed_fod_id(
            Crypto.new(), date=self.schedule.end(3) + timedelta(days=1))))
        self.assertEqual(self.schedule.start(3), self.since())
        self.clock.advance(timedelta(hours=13))
        run(self.client.public_keys())
        self.assertEqual(3, self.fetches())
        self.assertIsNone(self.since())


class ConcurrentRefetchTests(unittest.TestCase):
    """Lookups at the same moment share one fetch when the held list is
    fetched again, whether for a date past its coverage or after a
    signature failure. The scripted answer yields to the event loop, so
    the second lookup waits while the first fetch is in flight."""

    def setUp(self):
        self.schedule = KeySchedule(ends_at=True)
        self.clock = FixedClock(self.schedule.start(3) + timedelta(days=1))
        self.transport = FakeTransport({"id/key/": self.slow_answer})
        self.client = DidClient(RESOURCE, endpoint=ENDPOINT,
                                transport=self.transport, now=self.clock)
        run(self.client.public_keys())

    async def slow_answer(self, request):
        await asyncio.sleep(0.01)
        return self.schedule.answer(request)

    def both(self, fod_id):
        async def gather():
            return await asyncio.gather(
                self.client.verify_signature_detailed(fod_id),
                self.client.verify_signature_detailed(fod_id))
        return asyncio.run(gather())

    def test_lookups_past_the_coverage_share_one_fetch(self):
        self.clock.advance(timedelta(minutes=2))
        first, second = self.both(signed_fod_id(
            Crypto.new(), date=self.schedule.end(3) + timedelta(days=3)))
        self.assertEqual(2, self.transport.count("id/key/"))
        self.assertEqual(SignatureReason.NO_KEY, first.reason)
        self.assertEqual(first, second)

    def test_signature_failures_share_one_fetch_and_its_answer(self):
        # The key in force was replaced, so the first check fails with the
        # held key and fetches the list again. The second waits for that
        # fetch and checks with its answer, rather than failing against
        # the list it would otherwise have held.
        replaced_at = self.clock.now + timedelta(hours=1)
        index = self.schedule.replace(3, replaced_at)
        self.clock.advance(timedelta(hours=3))
        first, second = self.both(signed_fod_id(
            self.schedule.crypto(index),
            date=replaced_at + timedelta(hours=1)))
        self.assertEqual(2, self.transport.count("id/key/"))
        self.assertEqual(SignatureReason.VERIFIED, first.reason)
        self.assertEqual(first, second)


class KeySelectionTests(unittest.TestCase):
    """Section 2.2 step 3: the key in force and its neighbours within the
    boundary tolerance, checked through the offline verification, which
    is what the selection is for.

    The dates below sit a long way either side of the allowance rather
    than close to it, because these tests are here to prove which key is
    tried and must not record how wide the allowance is."""

    def setUp(self):
        self.schedule = KeySchedule()
        self.transport = FakeTransport({"id/key/": (200, self.schedule.json())})
        self.client = DidClient(RESOURCE, endpoint=ENDPOINT,
                                transport=self.transport)

    def signed_by(self, index, date):
        return signed_fod_id(self.schedule.crypto(index), date=date)

    def test_key_in_force_is_the_latest_start_on_or_before_the_date(self):
        mid_week = self.schedule.start(2) + timedelta(days=3)
        self.assertEqual(self.schedule.start(2),
                         run(self.client.public_key_for(
                             self.signed_by(2, mid_week))).starts_at)
        self.assertEqual(self.schedule.start(2),
                         run(self.client.public_key_for(
                             self.signed_by(2, self.schedule.start(2))))
                         .starts_at)

    def test_earlier_neighbour_within_the_tolerance_after_a_boundary(self):
        # Comfortably inside the allowance, so both keys are tried.
        just_after = self.schedule.start(2) + timedelta(minutes=1)
        self.assertTrue(run(self.client.verify_signature(
            self.signed_by(1, just_after))))
        self.assertTrue(run(self.client.verify_signature(
            self.signed_by(2, just_after))))

    def test_earlier_neighbour_not_tried_beyond_the_tolerance(self):
        # Far enough past the boundary to be outside any allowance.
        later = self.schedule.start(2) + timedelta(hours=1)
        self.assertFalse(run(self.client.verify_signature(
            self.signed_by(1, later))))
        self.assertTrue(run(self.client.verify_signature(
            self.signed_by(2, later))))

    def test_later_neighbour_within_the_tolerance_before_a_boundary(self):
        # Comfortably inside the allowance, so both keys are tried.
        just_before = self.schedule.start(2) - timedelta(minutes=1)
        self.assertTrue(run(self.client.verify_signature(
            self.signed_by(2, just_before))))
        self.assertTrue(run(self.client.verify_signature(
            self.signed_by(1, just_before))))

    def test_later_neighbour_not_tried_beyond_the_tolerance(self):
        # Far enough before the boundary to be outside any allowance.
        earlier = self.schedule.start(2) - timedelta(hours=1)
        self.assertFalse(run(self.client.verify_signature(
            self.signed_by(2, earlier))))

    def test_no_candidate_before_the_schedule(self):
        before = self.schedule.start(0) - timedelta(hours=1)
        check = run(self.client.verify_signature_detailed(
            self.signed_by(0, before)))
        self.assertFalse(check.valid)
        self.assertEqual(SignatureReason.NO_KEY, check.reason)

    def test_key_from_a_much_earlier_period_is_never_tried(self):
        # The key for the first week must not sign something dated in the
        # fourth, which is the rule that makes a leak bounded.
        fourth_week = self.schedule.start(3) + timedelta(days=2)
        check = run(self.client.verify_signature_detailed(
            self.signed_by(0, fourth_week)))
        self.assertFalse(check.valid)
        self.assertEqual(SignatureReason.SIGNATURE, check.reason)


class OfflineVerificationTests(unittest.TestCase):
    """Section 2.2: version, length and signature."""

    def setUp(self):
        self.schedule = KeySchedule()
        self.transport = FakeTransport({"id/key/": (200, self.schedule.json())})
        self.client = DidClient(RESOURCE, endpoint=ENDPOINT,
                                transport=self.transport)
        self.date = self.schedule.start(1) + timedelta(days=2)
        self.crypto = self.schedule.crypto(1)

    def test_true_with_the_real_key(self):
        check = run(self.client.verify_signature_detailed(
            signed_fod_id(self.crypto, date=self.date)))
        self.assertTrue(check.valid)
        self.assertEqual(SignatureReason.VERIFIED, check.reason)

    def test_accepts_the_base64_string_form(self):
        fod_id = signed_fod_id(self.crypto, date=self.date)
        self.assertTrue(run(
            self.client.verify_signature(fod_id.as_base64_url())))

    def test_false_with_the_wrong_key(self):
        check = run(self.client.verify_signature_detailed(
            signed_fod_id(Crypto.new(), date=self.date)))
        self.assertFalse(check.valid)
        self.assertEqual(SignatureReason.SIGNATURE, check.reason)

    def test_false_for_version_2(self):
        fod_id = signed_fod_id(self.crypto, date=self.date,
                               version=Version.VERSION2)
        check = run(self.client.verify_signature_detailed(fod_id))
        self.assertFalse(check.valid)
        self.assertEqual(SignatureReason.VERSION, check.reason)
        # Not a network failure: no key was needed to refuse it.
        self.assertEqual(0, self.transport.count("id/key/"))

    def test_false_for_a_payload_shorter_than_the_base(self):
        # The reader keeps a header-only Reserved payload, so that is the
        # one short shape that reaches the verifier.
        payload = bytes([0b1100_0001, 0, 0, 0, 0])
        fod_id = signed_fod_id(self.crypto, payload=payload, date=self.date)
        check = run(self.client.verify_signature_detailed(fod_id))
        self.assertFalse(check.valid)
        self.assertEqual(SignatureReason.LENGTH, check.reason)

    def test_random_type_base_is_twenty_one_bytes(self):
        fod_id = signed_fod_id(self.crypto, payload=random_payload(),
                               date=self.date)
        self.assertTrue(run(self.client.verify_signature(fod_id)))

    def test_true_for_a_payload_longer_than_the_base(self):
        fod_id = signed_fod_id(self.crypto, payload=context_payload(),
                               date=self.date)
        self.assertGreater(len(fod_id.payload), PAYLOAD_LENGTH)
        self.assertTrue(run(self.client.verify_signature(fod_id)))

    def test_true_for_a_payload_far_longer_than_the_base(self):
        # A context section of a version this package does not know
        # about may be any length, so no upper bound is applied here.
        fod_id = signed_fod_id(
            self.crypto, payload=context_payload() + bytes(200),
            date=self.date)
        self.assertTrue(run(self.client.verify_signature(fod_id)))

    def test_true_for_a_long_creator_domain(self):
        # The creator domain is a deployment parameter, so a
        # self-hosted container may sign with a long one.
        fod_id = signed_fod_id(
            self.crypto, payload=context_payload(), date=self.date,
            domain="identifiers." + ("a" * 120) + ".example")
        self.assertTrue(run(self.client.verify_signature(fod_id)))

    def test_verify_signature_refuses_far_too_long_text(self):
        # Obviously malformed input is refused before it is decoded
        # and before any key is fetched.
        with self.assertRaises(ValueError):
            run(self.client.verify_signature("A" * 5000))
        self.assertEqual(0, self.transport.count("id/key/"))

    def test_public_key_for_refuses_far_too_long_text(self):
        with self.assertRaises(ValueError):
            run(self.client.public_key_for("A" * 5000))
        self.assertEqual(0, self.transport.count("id/key/"))


class CloudVerifyTests(unittest.TestCase):
    """Section 2.3: the verify endpoint."""

    def setUp(self):
        self.transport = FakeTransport()
        self.client = DidClient(RESOURCE, LICENCE, ENDPOINT,
                                transport=self.transport)
        self.fod_id = signed_fod_id(Crypto.new())

    def test_200_valid(self):
        self.transport.answers["id/verify/"] = (200, '{"valid":true}')
        self.assertTrue(run(self.client.verify(self.fod_id)))
        request = self.transport.last()
        self.assertEqual("GET", request.get_method())
        parsed = urllib.parse.urlparse(request.full_url)
        self.assertEqual("/api/v4/id/verify/" + RESOURCE, parsed.path)
        query = urllib.parse.parse_qs(parsed.query)
        # Under both names so hosts that read either parameter can verify it.
        self.assertEqual([self.fod_id.as_base64_url()], query["51did"])
        self.assertEqual([self.fod_id.as_base64_url()], query["owid"])
        self.assertEqual({"51did", "owid"}, set(query))
        self.assertNotIn(LICENCE, request.full_url)
        self.assertEqual(USER_AGENT, request.get_header("User-agent"))

    def test_400_invalid(self):
        self.transport.answers["id/verify/"] = (400, '{"valid":false}')
        self.assertFalse(run(self.client.verify(self.fod_id)))

    def test_400_errors_from_the_cloud_raises_the_argument_error(self):
        # A string that parses here can still be refused by the cloud, for
        # example one from a creator the cloud does not know, and the
        # cloud's own message is what the error then carries.
        self.transport.answers["id/verify/"] = (
            400, '{"errors":["Value for 51did is not a 51Did this service '
                 'issued."]}')
        with self.assertRaises(DidArgumentError) as raised:
            run(self.client.verify(self.fod_id.as_base64_url()))
        self.assertIsInstance(raised.exception, ValueError)
        self.assertIn("not a 51Did this service issued",
                      str(raised.exception))
        self.assertEqual(400, raised.exception.status_code)

    def test_string_form_is_sent_as_given_and_encoded(self):
        # A payload of 0xFB bytes encodes to "+/v7" whatever the alignment,
        # so the standard form carries both characters that need encoding.
        payload = bytearray(probabilistic_payload())
        for i in range(MATCH_KEY_LENGTH):
            payload[MATCH_KEY_OFFSET + i] = 0xFB
        standard = signed_fod_id(Crypto.new(), bytes(payload)).as_base64()
        self.assertIn("+", standard)
        self.assertIn("/", standard)
        self.transport.answers["id/verify/"] = (200, '{"valid":true}')
        run(self.client.verify(standard))
        encoded = urllib.parse.quote(standard, safe="")
        self.assertIn("51did=" + encoded, self.transport.last().full_url)
        self.assertIn("owid=" + encoded, self.transport.last().full_url)

    def test_padded_and_unpadded_forms_are_both_accepted(self):
        fod_id = signed_fod_id(Crypto.new(), payload=context_payload())
        self.transport.answers["id/verify/"] = (200, '{"valid":true}')
        self.assertTrue(run(self.client.verify(fod_id.as_base64())))
        self.assertTrue(run(self.client.verify(fod_id.as_base64_url())))
        self.assertEqual(2, self.transport.count("id/verify/"))

    def test_verify_refuses_far_too_long_text_before_transport(self):
        with self.assertRaises(ValueError):
            run(self.client.verify("A" * 5000))
        self.assertEqual(0, len(self.transport.requests))

    def test_other_status_raises_the_client_error(self):
        self.transport.answers["id/verify/"] = (500, "boom")
        with self.assertRaises(DidClientError) as raised:
            run(self.client.verify(self.fod_id))
        self.assertEqual(500, raised.exception.status_code)
        self.assertEqual("boom", raised.exception.body)

    def test_only_a_200_can_be_valid(self):
        body = '{"valid":true,"humanConfidence":"High"}'
        # A 400 is invalid whatever its body says.
        self.transport.answers["id/verify/"] = (400, body)
        self.assertIs(False, run(self.client.verify(self.fod_id)))
        self.assertEqual(CloudVerification(False),
                         run(self.client.verify_detailed(self.fod_id)))
        # Any other status is an error whatever its body says.
        for status in (201, 403, 404, 500, 503):
            with self.subTest(status=status):
                self.transport.answers["id/verify/"] = (status, body)
                for call in (self.client.verify, self.client.verify_detailed):
                    with self.assertRaises(DidClientError) as raised:
                        run(call(self.fod_id))
                    self.assertEqual(status, raised.exception.status_code)
                    self.assertNotIsInstance(raised.exception,
                                             DidArgumentError)

    def test_transport_failure_propagates_as_the_io_error(self):
        self.transport.answers["id/verify/"] = urllib.error.URLError(
            "no route to host")
        with self.assertRaises(OSError):
            run(self.client.verify(self.fod_id))


REDEEMED_WITH_FACTORS = json.dumps({
    "signature": "verified",
    "context": "mismatch",
    "factors": {"transport": "verified", "device": "mismatch",
                "browserip": "verified", "connectionip": "verified",
                "asn": None, "platformname": "verified",
                "platformversion": "mismatch", "browsername": "verified",
                "browserversion": "misconfigured"},
    "verifiedAt": "2026-08-07T09:15:32Z",
    "secondsSinceVerified": 2,
})

#: The four factors cloud release 4.4.38 reports in place of the single
#: browser factor, in the order the cloud lists them.
BROWSER_FACTORS = (
    "platformname", "platformversion", "browsername", "browserversion")

#: A redemption in the shape the cloud sent before release 4.4.38, with
#: one browser factor and none of the four that replaced it.
REDEEMED_WITH_THE_OLD_BROWSER_FACTOR = json.dumps({
    "signature": "verified",
    "context": "mismatch",
    "factors": {"transport": "verified", "device": "verified",
                "browserip": "verified", "connectionip": "verified",
                "asn": "verified", "browser": "mismatch"},
    "verifiedAt": "2026-08-07T09:15:32Z",
    "secondsSinceVerified": 2,
})

#: A redemption where the creating service recorded no value for two
#: factors, alongside a mismatch, a misconfigured factor and verified ones.
REDEEMED_WITH_NOT_RECORDED_FACTORS = json.dumps({
    "signature": "verified",
    "context": "mismatch",
    "factors": {"transport": "notrecorded", "device": "verified",
                "browserip": "mismatch", "connectionip": "verified",
                "asn": "misconfigured", "platformname": "verified",
                "platformversion": "notrecorded",
                "browsername": "verified",
                "browserversion": "verified"},
    "verifiedAt": "2026-09-26T09:15:32Z",
    "secondsSinceVerified": 2,
})

#: A redemption carrying a factor value this package does not list.
REDEEMED_WITH_AN_UNKNOWN_FACTOR_VALUE = json.dumps({
    "signature": "verified",
    "context": "mismatch",
    "factors": {"transport": "somethingnewer"},
})

REDEEMED_WITHOUT_FACTORS = json.dumps({
    "signature": "verified",
    "context": "verified",
    "verifiedAt": "2026-08-07T09:15:32Z",
    "secondsSinceVerified": 1,
})


class RedeemTests(unittest.TestCase):
    """Section 2.4: every redeem outcome and the shape of the request."""

    def setUp(self):
        self.transport = FakeTransport()
        self.client = DidClient(RESOURCE, LICENCE, ENDPOINT,
                                transport=self.transport)
        self.fod_id = signed_fod_id(Crypto.new())

    def redeem(self, status, body, challenge="abc123"):
        self.transport.answers["id/redeem"] = (status, body)
        return run(self.client.redeem(self.fod_id, "sealed-result", challenge))

    def test_request_is_a_post_with_every_field_in_the_body(self):
        self.redeem(200, REDEEMED_WITHOUT_FACTORS)
        request = self.transport.last()
        self.assertEqual("POST", request.get_method())
        self.assertEqual(ENDPOINT + "id/redeem", request.full_url)
        self.assertEqual("application/x-www-form-urlencoded",
                         request.get_header("Content-type"))
        self.assertEqual(USER_AGENT, request.get_header("User-agent"))
        form = form_of(request)
        self.assertEqual({
            "resource": RESOURCE,
            "51did": self.fod_id.as_base64_url(),
            "sealedResult": "sealed-result",
            "transaction": "abc123",
            # The obsolete names carry the same values, for a cloud that
            # reads only those.
            "result": "sealed-result",
            "challenge": "abc123",
            "license": LICENCE,
        }, form)
        # No credential in the URL, because a query string is written to
        # access logs.
        self.assertNotIn(LICENCE, request.full_url)
        self.assertNotIn(RESOURCE, request.full_url)
        self.assertNotIn("?", request.full_url)

    def test_licence_is_omitted_when_none_was_given(self):
        client = DidClient(RESOURCE, endpoint=ENDPOINT,
                           transport=self.transport)
        self.transport.answers["id/redeem"] = (200, REDEEMED_WITHOUT_FACTORS)
        run(client.redeem(self.fod_id, "sealed-result", "abc123"))
        form = form_of(self.transport.last())
        self.assertNotIn("license", form)
        self.assertEqual(RESOURCE, form["resource"])

    def test_redeemed_with_factors(self):
        result = self.redeem(200, REDEEMED_WITH_FACTORS)
        self.assertEqual(200, result.status_code)
        self.assertEqual(ContextResult.MISMATCH, result.context)
        self.assertEqual("mismatch", result.context_raw)
        self.assertEqual(SignatureResult.VERIFIED, result.signature)
        self.assertEqual({
            "transport": FactorResult.VERIFIED,
            "device": FactorResult.MISMATCH,
            "browserip": FactorResult.VERIFIED,
            "connectionip": FactorResult.VERIFIED,
            # A null is not one of the four words, so it is a mismatch.
            "asn": FactorResult.MISMATCH,
            "platformname": FactorResult.VERIFIED,
            "platformversion": FactorResult.MISMATCH,
            "browsername": FactorResult.VERIFIED,
            "browserversion": FactorResult.MISCONFIGURED,
        }, result.factors)
        self.assertEqual(datetime(2026, 8, 7, 9, 15, 32,
                                  tzinfo=timezone.utc), result.verified_at)
        self.assertEqual(2, result.seconds_since_verified)
        self.assertEqual(REDEEMED_WITH_FACTORS, result.raw)

    def test_the_four_browser_factors_are_read_in_the_cloud_order(self):
        result = self.redeem(200, REDEEMED_WITH_FACTORS)
        self.assertEqual(
            ("transport", "device", "browserip", "connectionip", "asn")
            + BROWSER_FACTORS,
            tuple(result.factors))
        self.assertNotIn("browser", result.factors)
        # A version mismatch beside a verified name is an upgrade, and a
        # factor the service could not determine is never a mismatch.
        self.assertIs(FactorResult.VERIFIED,
                      result.factors["platformname"])
        self.assertIs(FactorResult.MISMATCH,
                      result.factors["platformversion"])
        self.assertIs(FactorResult.MISCONFIGURED,
                      result.factors["browserversion"])
        self.assertIsNot(FactorResult.MISMATCH,
                         result.factors["browserversion"])

    def test_a_factor_the_creator_did_not_record_is_its_own_outcome(self):
        result = self.redeem(200, REDEEMED_WITH_NOT_RECORDED_FACTORS)
        self.assertIs(FactorResult.NOT_RECORDED,
                      result.factors["transport"])
        self.assertIs(FactorResult.NOT_RECORDED,
                      result.factors["platformversion"])
        self.assertIs(FactorResult.MISMATCH, result.factors["browserip"])
        self.assertIs(FactorResult.MISCONFIGURED, result.factors["asn"])
        self.assertIs(FactorResult.VERIFIED, result.factors["device"])
        # A factor the creating service recorded no value for is neither a
        # mismatch nor the checking service's own failure.
        self.assertIsNot(FactorResult.MISMATCH, result.factors["transport"])
        self.assertIsNot(FactorResult.MISCONFIGURED,
                         result.factors["transport"])
        self.assertEqual(
            json.loads(REDEEMED_WITH_NOT_RECORDED_FACTORS)["factors"],
            result.to_dict()["factors"])

    # A word this package does not list is a mismatch, so a value a newer
    # service sends never reads as a factor that matched or one that could
    # not be compared.
    def test_a_factor_word_this_package_does_not_list_is_a_mismatch(self):
        result = self.redeem(200, REDEEMED_WITH_AN_UNKNOWN_FACTOR_VALUE)
        self.assertIs(FactorResult.MISMATCH, result.factors["transport"])
        self.assertEqual("mismatch", result.to_dict()["factors"]["transport"])

    # A null is not one of the four words either, so it is a mismatch too,
    # and never reads as a factor that matched or one that could not be
    # compared.
    def test_a_null_factor_is_a_mismatch(self):
        body = json.dumps({
            "signature": "verified", "context": "mismatch",
            "factors": {"transport": None}})
        result = self.redeem(200, body)
        self.assertIs(FactorResult.MISMATCH, result.factors["transport"])
        self.assertEqual("mismatch", result.to_dict()["factors"]["transport"])

    def test_each_listed_factor_word_is_read_only_from_its_own_word(self):
        for word, expected in (
                ("verified", FactorResult.VERIFIED),
                ("mismatch", FactorResult.MISMATCH),
                ("misconfigured", FactorResult.MISCONFIGURED),
                ("notrecorded", FactorResult.NOT_RECORDED),
                # The words are compared without regard to case.
                ("Verified", FactorResult.VERIFIED),
                ("MISMATCH", FactorResult.MISMATCH),
                ("Misconfigured", FactorResult.MISCONFIGURED),
                ("NotRecorded", FactorResult.NOT_RECORDED),
                ("", FactorResult.MISMATCH),
                ("not recorded", FactorResult.MISMATCH),
                (7, FactorResult.MISMATCH),
                (True, FactorResult.MISMATCH)):
            body = json.dumps({
                "signature": "verified", "context": "mismatch",
                "factors": {"transport": word}})
            result = self.redeem(200, body)
            self.assertIs(expected, result.factors["transport"], repr(word))

    def test_the_factor_outcomes_are_the_words_the_cloud_writes(self):
        self.assertEqual(
            ["verified", "mismatch", "misconfigured", "notrecorded"],
            [member.value for member in FactorResult])

    def test_the_old_browser_factor_populates_none_of_the_four(self):
        result = self.redeem(200, REDEEMED_WITH_THE_OLD_BROWSER_FACTOR)
        for name in BROWSER_FACTORS:
            with self.subTest(factor=name):
                self.assertNotIn(name, result.factors)
                self.assertIsNone(result.factors.get(name))

    def test_redeemed_without_factors(self):
        result = self.redeem(200, REDEEMED_WITHOUT_FACTORS)
        self.assertEqual(ContextResult.VERIFIED, result.context)
        self.assertIsNone(result.factors)
        self.assertEqual(1, result.seconds_since_verified)

    def test_to_dict_is_the_cloud_shape(self):
        # Each factor is written as this package read it, so the null for
        # asn comes back as a mismatch.
        expected = json.loads(REDEEMED_WITH_FACTORS)
        expected["factors"]["asn"] = "mismatch"
        self.assertEqual(expected,
                         self.redeem(200, REDEEMED_WITH_FACTORS).to_dict())
        self.assertEqual(json.loads(REDEEMED_WITHOUT_FACTORS),
                         self.redeem(200, REDEEMED_WITHOUT_FACTORS).to_dict())

    def test_expired(self):
        result = self.redeem(200, '{"context":"expired","verifiedAt":'
                                  '"2026-08-07T09:15:32Z",'
                                  '"secondsSinceVerified":14}')
        self.assertEqual(ContextResult.EXPIRED, result.context)
        self.assertEqual(SignatureResult.UNKNOWN, result.signature)
        self.assertEqual(14, result.seconds_since_verified)
        self.assertIsNotNone(result.verified_at)
        self.assertEqual({"context": "expired",
                          "verifiedAt": "2026-08-07T09:15:32Z",
                          "secondsSinceVerified": 14}, result.to_dict())

    def test_replayed(self):
        result = self.redeem(200, '{"context":"replayed"}')
        self.assertEqual(ContextResult.REPLAYED, result.context)
        self.assertIsNone(result.verified_at)
        self.assertIsNone(result.seconds_since_verified)
        self.assertEqual({"context": "replayed"}, result.to_dict())

    def test_unreadable(self):
        result = self.redeem(200, '{"context":"unreadable"}')
        self.assertEqual(ContextResult.UNREADABLE, result.context)

    def test_nocontext_and_notcheckable(self):
        self.assertEqual(ContextResult.NO_CONTEXT, self.redeem(
            200, '{"signature":"verified","context":"nocontext",'
                 '"verifiedAt":"2026-08-07T09:15:32Z",'
                 '"secondsSinceVerified":0}').context)
        self.assertEqual(ContextResult.NOT_CHECKABLE, self.redeem(
            200, '{"signature":"invalid","context":"notcheckable",'
                 '"verifiedAt":"2026-08-07T09:15:32Z",'
                 '"secondsSinceVerified":0}').context)

    def test_503_unconfirmed_is_a_result(self):
        result = self.redeem(503, '{"context":"unconfirmed"}')
        self.assertEqual(503, result.status_code)
        self.assertEqual(ContextResult.UNCONFIRMED, result.context)

    def test_unknown_context_string_maps_to_unreadable_and_keeps_raw(self):
        result = self.redeem(200, '{"context":"somethingnew"}')
        self.assertEqual(ContextResult.UNREADABLE, result.context)
        self.assertEqual("somethingnew", result.context_raw)
        self.assertEqual("unreadable", result.to_dict()["context"])

    def test_400_errors_raises_the_argument_error(self):
        with self.assertRaises(DidArgumentError) as raised:
            self.redeem(400, '{"errors":["\'zzz\' is not a valid '
                             'Base64-encoded 51Did."]}')
        self.assertIn("not a valid Base64-encoded 51Did",
                      str(raised.exception))
        self.assertEqual(400, raised.exception.status_code)

    def test_404_raises_not_supported(self):
        with self.assertRaises(DidNotSupportedError) as raised:
            self.redeem(404, "Not Found")
        self.assertEqual(404, raised.exception.status_code)
        self.assertEqual("Not Found", raised.exception.body)

    def test_404_names_the_endpoint_without_keys(self):
        with self.assertRaises(DidNotSupportedError) as raised:
            self.redeem(404, "Not Found")
        message = str(raised.exception)
        self.assertIn(ENDPOINT + "id/redeem", message)
        self.assertIn("does not offer the creator context", message)
        self.assertNotIn(RESOURCE, message)
        self.assertNotIn(LICENCE, message)

    def test_other_status_raises_the_client_error(self):
        with self.assertRaises(DidClientError) as raised:
            self.redeem(500, "boom")
        self.assertEqual(500, raised.exception.status_code)
        self.assertNotIsInstance(raised.exception, DidNotSupportedError)
        self.assertNotIsInstance(raised.exception, DidArgumentError)

    def test_200_that_is_not_a_json_object_reads_as_unreadable(self):
        # Neither raised nor read as a pass: the redemption and the context
        # are unreadable and the signature unknown.
        for body in ("<html>", "", "null", "[]", '"verified"', "7"):
            with self.subTest(body=body):
                result = self.redeem(200, body)
                self.assertIs(RedeemStatus.UNREADABLE, result.status)
                self.assertEqual(ContextResult("unreadable"), result.context)
                self.assertIs(SignatureResult.UNKNOWN, result.signature)
                self.assertEqual(body, result.raw)
                self.assertEqual(200, result.status_code)

    def test_200_with_neither_status_nor_context_reads_as_unreadable(self):
        # A signature member in such an answer is not read.
        for body in ('{"signature":"verified"}',
                     '{"signature":"invalid","humanConfidence":"High"}',
                     '{"status":null,"context":null,'
                     '"signature":"verified"}', '{}'):
            with self.subTest(body=body):
                result = self.redeem(200, body)
                self.assertIs(RedeemStatus.UNREADABLE, result.status)
                self.assertEqual(ContextResult("unreadable"), result.context)
                self.assertIs(SignatureResult.UNKNOWN, result.signature)

    def test_transport_failure_propagates_as_the_io_error(self):
        self.transport.answers["id/redeem"] = urllib.error.URLError(
            "connection refused")
        with self.assertRaises(OSError):
            run(self.client.redeem(self.fod_id, "sealed-result", "abc123"))

    def test_string_identifier_is_sent_as_given(self):
        # The padded standard form goes as given rather than being
        # converted to the URL-safe form a parsed identifier is sent in.
        text = self.fod_id.as_base64()
        self.assertTrue(text.endswith("="))
        self.transport.answers["id/redeem"] = (200, '{"context":"unreadable"}')
        run(self.client.redeem(text, "sealed-result", None))
        form = form_of(self.transport.last())
        self.assertEqual(text, form["51did"])
        self.assertEqual("", form["transaction"])
        self.assertEqual("", form["challenge"])

    def test_redeem_refuses_far_too_long_text_before_the_form(self):
        with self.assertRaises(ValueError):
            run(self.client.redeem("A" * 5000, "sealed-result"))
        self.assertEqual(0, len(self.transport.requests))

    def test_result_class_can_be_built_from_a_response_directly(self):
        result = RedeemResult.from_response(200, REDEEMED_WITHOUT_FACTORS)
        self.assertEqual(ContextResult.VERIFIED, result.context)


#: The reason the cloud gives in place of the Human Confidence Value to a
#: call whose licence key is not valid for Human Confidence.
HUMAN_CONFIDENCE_NULL_REASON = (
    "humanConfidence is a paid feature. You need a License Key valid for "
    "Human Confidence, presented on this call, to retrieve it. Visit "
    "https://51degrees.com/pricing for details")

#: The package's reason for no Human Confidence Value where an answer that
#: verified or redeemed a 51Did held neither humanConfidence nor
#: humanConfidenceNullReason.
NEITHER_MEMBER_REASON = (
    "No value: the remote server returned no Human Confidence Value. Check "
    "that the cloud endpoint supports Human Confidence.")

#: The message the cloud adds for the obsolete name of the sealed result.
OBSOLETE_RESULT_MESSAGE = "result is obsolete. Use sealedResult."


def with_new_fields(body, **fields):
    """A recorded answer from before ``status`` and ``humanConfidence``
    were added, with the fields the cloud now adds beside it."""
    answer = json.loads(body)
    answer.update(fields)
    return json.dumps(answer)


#: Each answer the redeem endpoint gave before ``status`` and
#: ``humanConfidence`` were added, with the HTTP status, paired with the
#: same answer as the cloud gives it now. The new answers are recorded with
#: the Value for a licence key valid for Human Confidence, the reason for
#: one that is not, and the ``obsolete`` messages a call using an obsolete
#: name gets.
TODAY_AND_NEW_REDEEM_ANSWERS = (
    (200, REDEEMED_WITH_FACTORS, with_new_fields(
        REDEEMED_WITH_FACTORS, humanConfidence="High", status="success")),
    (200, REDEEMED_WITHOUT_FACTORS, with_new_fields(
        REDEEMED_WITHOUT_FACTORS,
        humanConfidenceNullReason=HUMAN_CONFIDENCE_NULL_REASON,
        status="success")),
    (200, REDEEMED_WITH_NOT_RECORDED_FACTORS, with_new_fields(
        REDEEMED_WITH_NOT_RECORDED_FACTORS, humanConfidence="Absent",
        status="success", obsolete=[OBSOLETE_RESULT_MESSAGE])),
    (200, '{"context":"expired","verifiedAt":"2026-08-07T09:15:32Z",'
          '"secondsSinceVerified":14}',
     '{"context":"expired","status":"expired",'
     '"verifiedAt":"2026-08-07T09:15:32Z","secondsSinceVerified":14}'),
    (200, '{"context":"replayed"}',
     '{"context":"replayed","status":"replayed"}'),
    (200, '{"context":"unreadable"}',
     '{"context":"unreadable","status":"unreadable","obsolete":'
     '["result is obsolete. Use sealedResult.",'
     '"challenge is obsolete. Use transaction."]}'),
    (503, '{"context":"unconfirmed"}',
     '{"context":"unconfirmed","status":"unconfirmed"}'),
)


def members_today(result):
    """Every member a redeem answer had before ``status`` and
    ``humanConfidence`` were added, read as a caller reads them."""
    return {
        "status_code": result.status_code,
        "context": result.context,
        "context_raw": result.context_raw,
        "signature": result.signature,
        "factors": result.factors,
        "verified_at": result.verified_at,
        "seconds_since_verified": result.seconds_since_verified,
        "to_dict": result.to_dict(),
        "repr": repr(result),
    }


class NewRedeemAnswerTests(unittest.TestCase):
    """The redeem answers now carry ``status``, and on success the Human
    Confidence Value or the reason it is left out, beside the fields they
    always had. Every member a caller read before reads the same, and the
    new members read the new fields."""

    def setUp(self):
        self.transport = FakeTransport()
        self.client = DidClient(RESOURCE, LICENCE, ENDPOINT,
                                transport=self.transport)
        self.fod_id = signed_fod_id(Crypto.new())

    def redeem(self, status, body):
        self.transport.answers["id/redeem"] = (status, body)
        return run(self.client.redeem(self.fod_id, "sealed-result", "abc"))

    def test_every_member_reads_a_new_answer_as_it_reads_today_s(self):
        for status, today, new in TODAY_AND_NEW_REDEEM_ANSWERS:
            with self.subTest(answer=today):
                self.assertEqual(
                    members_today(self.redeem(status, today)),
                    members_today(self.redeem(status, new)))

    def test_reading_a_new_answer_gives_no_warning(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            for status, _, new in TODAY_AND_NEW_REDEEM_ANSWERS:
                self.redeem(status, new)
        self.assertEqual([], [str(w.message) for w in caught])

    def test_success_with_the_value(self):
        result = self.redeem(200, TODAY_AND_NEW_REDEEM_ANSWERS[0][2])
        self.assertIs(RedeemStatus.SUCCESS, result.status)
        self.assertEqual("success", result.status_raw)
        self.assertIs(HumanConfidenceValue.HIGH, result.human_confidence)
        self.assertIsNone(result.human_confidence_null_reason)

    def test_success_without_a_key_valid_for_human_confidence(self):
        result = self.redeem(200, TODAY_AND_NEW_REDEEM_ANSWERS[1][2])
        self.assertIs(RedeemStatus.SUCCESS, result.status)
        self.assertIsNone(result.human_confidence)
        self.assertEqual(HUMAN_CONFIDENCE_NULL_REASON,
                         result.human_confidence_null_reason)

    def test_success_for_a_51did_that_carries_no_value(self):
        result = self.redeem(200, TODAY_AND_NEW_REDEEM_ANSWERS[2][2])
        self.assertIs(RedeemStatus.SUCCESS, result.status)
        self.assertIs(HumanConfidenceValue.ABSENT, result.human_confidence)

    def test_each_value_is_read_from_its_own_word(self):
        for word, expected in (
                ("High", HumanConfidenceValue.HIGH),
                ("Medium", HumanConfidenceValue.MEDIUM),
                ("Low", HumanConfidenceValue.LOW),
                ("Absent", HumanConfidenceValue.ABSENT),
                # The words are compared without regard to case.
                ("high", HumanConfidenceValue.HIGH),
                ("ABSENT", HumanConfidenceValue.ABSENT),
                # Any other value the cloud sends is Absent, never High,
                # Medium or Low.
                ("Unknown", HumanConfidenceValue.ABSENT),
                ("Highest", HumanConfidenceValue.ABSENT),
                ("", HumanConfidenceValue.ABSENT),
                (7, HumanConfidenceValue.ABSENT),
                (True, HumanConfidenceValue.ABSENT),
                # A null is no Value at all.
                (None, None)):
            with self.subTest(word=word):
                body = with_new_fields(REDEEMED_WITHOUT_FACTORS,
                                       humanConfidence=word,
                                       status="success")
                self.assertIs(expected,
                              self.redeem(200, body).human_confidence)

    def test_an_unknown_value_keeps_the_word_as_sent(self):
        result = self.redeem(200, with_new_fields(
            REDEEMED_WITHOUT_FACTORS, humanConfidence="Highest",
            status="success"))
        self.assertIs(HumanConfidenceValue.ABSENT, result.human_confidence)
        self.assertEqual("Highest", result.human_confidence_raw)
        self.assertEqual(
            "High", self.redeem(
                200, TODAY_AND_NEW_REDEEM_ANSWERS[0][2]).human_confidence_raw)

    def test_a_missing_value_is_none_not_absent(self):
        # Told apart from an unknown word: no field means no Value, with
        # the cloud's reason where it gave one.
        result = self.redeem(200, TODAY_AND_NEW_REDEEM_ANSWERS[1][2])
        self.assertIsNone(result.human_confidence)
        self.assertIsNone(result.human_confidence_raw)
        self.assertEqual(HUMAN_CONFIDENCE_NULL_REASON,
                         result.human_confidence_null_reason)
        result = self.redeem(200, with_new_fields(
            REDEEMED_WITHOUT_FACTORS, status="success"))
        self.assertIsNone(result.human_confidence)
        self.assertIsNone(result.human_confidence_raw)

    def test_503_is_unconfirmed_whatever_the_body_says(self):
        for body in ("", "Service Unavailable", "[]",
                     '{"context":"unconfirmed"}',
                     with_new_fields(REDEEMED_WITH_FACTORS,
                                     humanConfidence="High",
                                     status="success"),
                     '{"context":"verified","signature":"verified"}'):
            with self.subTest(body=body):
                result = self.redeem(503, body)
                self.assertEqual(503, result.status_code)
                self.assertIs(RedeemStatus.UNCONFIRMED, result.status)
                self.assertEqual("unconfirmed", result.context.value)
                self.assertEqual("unconfirmed", result.context_raw)
                self.assertEqual("unconfirmed", result.status_raw)
                self.assertEqual(body, result.raw)
                # Nothing else is read from the body of a 503.
                self.assertIsNone(result.human_confidence)
                self.assertIsNone(result.human_confidence_raw)
                self.assertIsNone(result.human_confidence_null_reason)
                self.assertIs(SignatureResult.UNKNOWN, result.signature)
                self.assertIsNone(result.factors)
                self.assertIsNone(result.verified_at)
                self.assertIsNone(result.seconds_since_verified)
                self.assertEqual({"context": "unconfirmed"},
                                 result.to_dict())

    def test_the_result_class_reads_a_503_directly(self):
        result = RedeemResult.from_response(503, "")
        self.assertIs(RedeemStatus.UNCONFIRMED, result.status)
        body = json.dumps({
            "status": "success", "context": "verified",
            "signature": "verified", "humanConfidence": "High",
            "humanConfidenceNullReason": HUMAN_CONFIDENCE_NULL_REASON,
            "factors": {"transport": "verified"},
            "verifiedAt": "2026-08-07T09:15:32Z",
            "secondsSinceVerified": 3})
        result = RedeemResult.from_response(503, body)
        self.assertIs(RedeemStatus.UNCONFIRMED, result.status)
        self.assertIs(ContextResult("unconfirmed"), result.context)
        self.assertEqual("unconfirmed", result.context_raw)
        self.assertEqual("unconfirmed", result.status_raw)
        self.assertIsNone(result.human_confidence)
        self.assertIsNone(result.human_confidence_raw)
        self.assertIsNone(result.human_confidence_null_reason)
        self.assertIs(SignatureResult.UNKNOWN, result.signature)
        self.assertIsNone(result.factors)
        self.assertIsNone(result.verified_at)
        self.assertIsNone(result.seconds_since_verified)
        self.assertEqual(body, result.raw)

    def test_the_values_are_the_words_the_cloud_writes(self):
        self.assertEqual(
            ["High", "Medium", "Low", "Absent"],
            [member.value for member in HumanConfidenceValue])

    def test_each_failure_status(self):
        for status, _, new in TODAY_AND_NEW_REDEEM_ANSWERS[3:]:
            word = json.loads(new)["status"]
            with self.subTest(status=word):
                result = self.redeem(status, new)
                self.assertIs(RedeemStatus(word), result.status)
                self.assertEqual(word, result.status_raw)
                # A sealed result that did not redeem has no unsealed
                # result, so no Value either.
                self.assertIsNone(result.human_confidence)
                self.assertIsNone(result.human_confidence_null_reason)

    def test_the_statuses_are_the_words_the_cloud_writes(self):
        self.assertEqual(
            ["success", "expired", "replayed", "unconfirmed", "unreadable"],
            [member.value for member in RedeemStatus])

    def test_a_status_this_package_does_not_know_reads_as_unreadable(self):
        result = self.redeem(
            200, '{"context":"somethingnew","status":"somethingnew"}')
        self.assertIs(RedeemStatus.UNREADABLE, result.status)
        self.assertEqual("somethingnew", result.status_raw)

    def test_the_status_is_read_from_status_rather_than_context(self):
        result = self.redeem(200, with_new_fields(
            REDEEMED_WITHOUT_FACTORS, status="replayed"))
        self.assertIs(RedeemStatus.REPLAYED, result.status)

    def test_an_answer_without_status_is_read_from_context(self):
        # A cloud from before status was added writes the failure word to
        # context, and a verdict only when the sealed result redeemed.
        for status, today, _ in TODAY_AND_NEW_REDEEM_ANSWERS:
            context = json.loads(today)["context"]
            expected = RedeemStatus(context) if context in (
                "expired", "replayed", "unreadable", "unconfirmed") \
                else RedeemStatus.SUCCESS
            with self.subTest(context=context):
                result = self.redeem(status, today)
                self.assertIs(expected, result.status)
                # A 503 is read as unconfirmed without reading its body.
                self.assertEqual("unconfirmed" if status == 503 else "",
                                 result.status_raw)
                self.assertIsNone(result.human_confidence)
                # A cloud from before the Value sends no field, and the
                # package says so where the sealed result redeemed.
                self.assertEqual(
                    NEITHER_MEMBER_REASON
                    if expected is RedeemStatus.SUCCESS else None,
                    result.human_confidence_null_reason)
        for body in ('{"context":"nocontext"}',
                     '{"context":"misconfigured"}',
                     '{"context":"invaliddate"}'):
            with self.subTest(body=body):
                self.assertIs(RedeemStatus.SUCCESS,
                              self.redeem(200, body).status)
        for body in ('{"context":"somethingnew"}', '{"context":"success"}',
                     '{"context":"notcheckable"}', '{}', '{"status":7}'):
            with self.subTest(body=body):
                self.assertIs(RedeemStatus.UNREADABLE,
                              self.redeem(200, body).status)

    def test_without_status_only_the_five_verdicts_read_as_success(self):
        # A word outside the five verdicts and the four reasons is never
        # read as a pass. notcheckable is a ContextResult member but not a
        # verdict the check reaches, so it is no exception.
        verdicts = ("verified", "mismatch", "nocontext", "misconfigured",
                    "invaliddate")
        reasons = ("expired", "replayed", "unreadable", "unconfirmed")
        for word in verdicts:
            with self.subTest(context=word):
                self.assertIs(RedeemStatus.SUCCESS, self.redeem(
                    200, json.dumps({"context": word})).status)
        for word in reasons:
            with self.subTest(context=word):
                self.assertIs(RedeemStatus(word), self.redeem(
                    200, json.dumps({"context": word})).status)
        for word in ("notcheckable", "NotCheckable", "Verified", "success",
                     "pending"):
            with self.subTest(context=word):
                self.assertIs(RedeemStatus.UNREADABLE, self.redeem(
                    200, json.dumps({"context": word})).status)

    def test_to_dict_leaves_out_the_status_and_the_value(self):
        # The Value is for the server holding the licence key, never for
        # the page a server answers with to_dict.
        result = self.redeem(200, TODAY_AND_NEW_REDEEM_ANSWERS[0][2])
        body = result.to_dict()
        self.assertNotIn("status", body)
        self.assertNotIn("humanConfidence", body)
        self.assertNotIn("High", json.dumps(body))

    def test_the_result_class_reads_a_new_answer_directly(self):
        result = RedeemResult.from_response(
            200, TODAY_AND_NEW_REDEEM_ANSWERS[0][2])
        self.assertIs(RedeemStatus.SUCCESS, result.status)
        self.assertIs(HumanConfidenceValue.HIGH, result.human_confidence)


class RedeemArgumentTests(unittest.TestCase):
    """The redeem arguments ``sealed_result`` and ``transaction``, sent to
    the cloud under those names, and the obsolete ``result`` and
    ``challenge``, which still work with a DeprecationWarning."""

    def setUp(self):
        self.transport = FakeTransport(
            {"id/redeem": (200, REDEEMED_WITHOUT_FACTORS)})
        self.client = DidClient(RESOURCE, LICENCE, ENDPOINT,
                                transport=self.transport)
        self.fod_id = signed_fod_id(Crypto.new())

    def redeem(self, *args, **kwargs):
        """Redeems, and answers the form sent and the warnings given. The
        call is awaited from a coroutine in this file, as a server awaits
        it from its own, so a warning points at the line that awaited."""
        async def call():
            return await self.client.redeem(self.fod_id, *args, **kwargs)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            run(call())
        return form_of(self.transport.last()), caught

    def assert_sent(self, form, sealed_result, transaction):
        self.assertEqual(sealed_result, form["sealedResult"])
        self.assertEqual(transaction, form["transaction"])
        # The obsolete names carry the same values, for a cloud that reads
        # only those.
        self.assertEqual(sealed_result, form["result"])
        self.assertEqual(transaction, form["challenge"])

    def assert_obsolete(self, caught, *replacements):
        """One DeprecationWarning for each obsolete argument, naming its
        replacement and pointing at the line in this file that called."""
        self.assertEqual(len(replacements), len(caught),
                         [str(w.message) for w in caught])
        for warning, replacement in zip(caught, replacements):
            self.assertIs(DeprecationWarning, warning.category)
            self.assertIn("obsolete. Use " + replacement + ".",
                          str(warning.message))
            self.assertEqual(
                os.path.normcase(os.path.realpath(__file__)),
                os.path.normcase(os.path.realpath(warning.filename)))

    def test_the_new_names_by_keyword(self):
        form, caught = self.redeem(sealed_result="sealed", transaction="t1")
        self.assert_sent(form, "sealed", "t1")
        self.assertEqual([], caught)

    def test_the_new_names_by_position(self):
        form, caught = self.redeem("sealed", "t1")
        self.assert_sent(form, "sealed", "t1")
        self.assertEqual([], caught)

    def test_no_transaction_sends_an_empty_one(self):
        form, caught = self.redeem("sealed")
        self.assert_sent(form, "sealed", "")
        self.assertEqual([], caught)

    def test_an_explicit_none_sends_an_empty_sealed_result(self):
        form, caught = self.redeem(None)
        self.assert_sent(form, "", "")
        self.assertEqual([], caught)

    def test_result_still_works_and_warns(self):
        form, caught = self.redeem(result="sealed")
        self.assert_sent(form, "sealed", "")
        self.assert_obsolete(caught, "sealed_result")

    def test_challenge_still_works_and_warns(self):
        form, caught = self.redeem("sealed", challenge="t1")
        self.assert_sent(form, "sealed", "t1")
        self.assert_obsolete(caught, "transaction")

    def test_both_obsolete_names_still_work_and_warn(self):
        form, caught = self.redeem(result="sealed", challenge="t1")
        self.assert_sent(form, "sealed", "t1")
        self.assert_obsolete(caught, "sealed_result", "transaction")

    def test_the_new_names_win_over_the_obsolete_ones(self):
        form, caught = self.redeem("sealed", "t1", result="old",
                                   challenge="old")
        self.assert_sent(form, "sealed", "t1")
        self.assert_obsolete(caught, "sealed_result", "transaction")

    def test_an_explicit_transaction_wins_over_challenge_none_included(self):
        form, caught = self.redeem("sealed", None, challenge="old")
        self.assert_sent(form, "sealed", "")
        self.assert_obsolete(caught, "transaction")
        form, caught = self.redeem("sealed", transaction=None,
                                   challenge="old")
        self.assert_sent(form, "sealed", "")
        self.assert_obsolete(caught, "transaction")

    def test_no_sealed_result_raises_before_transport(self):
        with self.assertRaises(TypeError):
            run(self.client.redeem(self.fod_id))
        with self.assertRaises(TypeError):
            run(self.client.redeem(self.fod_id, transaction="t1"))
        self.assertEqual(0, len(self.transport.requests))


class LicenseKeyArgumentTests(unittest.TestCase):
    """The License Key is given as ``license_key``. The obsolete
    ``licence_key`` and ``has_licence_key`` still work, with a
    DeprecationWarning."""

    def setUp(self):
        self.transport = FakeTransport(
            {"id/redeem": (200, REDEEMED_WITHOUT_FACTORS)})
        self.fod_id = signed_fod_id(Crypto.new())

    def client(self, *args, **kwargs):
        """A client, and the warnings making it gave."""
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            client = DidClient(RESOURCE, *args, endpoint=ENDPOINT,
                               transport=self.transport, **kwargs)
        return client, caught

    def license_sent(self, client):
        run(client.redeem(self.fod_id, "sealed", "t1"))
        return form_of(self.transport.last()).get("license")

    def assert_obsolete(self, caught, name, replacement):
        self.assertEqual(1, len(caught), [str(w.message) for w in caught])
        self.assertIs(DeprecationWarning, caught[0].category)
        self.assertIn(name, str(caught[0].message))
        self.assertIn("obsolete. Use " + replacement + ".",
                      str(caught[0].message))
        self.assertEqual(
            os.path.normcase(os.path.realpath(__file__)),
            os.path.normcase(os.path.realpath(caught[0].filename)))

    def test_license_key_by_keyword(self):
        client, caught = self.client(license_key=LICENCE)
        self.assertEqual([], caught)
        self.assertTrue(client.has_license_key)
        self.assertEqual(LICENCE, self.license_sent(client))

    def test_license_key_by_position(self):
        client, caught = self.client(LICENCE)
        self.assertEqual([], caught)
        self.assertEqual(LICENCE, self.license_sent(client))

    def test_licence_key_still_works_and_warns(self):
        client, caught = self.client(licence_key=LICENCE)
        self.assert_obsolete(caught, "licence_key", "license_key")
        self.assertTrue(client.has_license_key)
        self.assertEqual(LICENCE, self.license_sent(client))

    def test_license_key_wins_over_licence_key(self):
        client, caught = self.client(license_key=LICENCE,
                                     licence_key="an-older-key")
        self.assert_obsolete(caught, "licence_key", "license_key")
        self.assertEqual(LICENCE, self.license_sent(client))

    def test_no_license_key_sends_none(self):
        client, caught = self.client()
        self.assertEqual([], caught)
        self.assertFalse(client.has_license_key)
        self.assertIsNone(self.license_sent(client))

    def test_has_licence_key_still_works_and_warns(self):
        for license_key, expected in ((LICENCE, True), (None, False)):
            with self.subTest(license_key=license_key):
                client, _ = self.client(license_key=license_key)
                with warnings.catch_warnings(record=True) as caught:
                    warnings.simplefilter("always")
                    held = client.has_licence_key
                self.assertIs(expected, held)
                self.assert_obsolete(caught, "has_licence_key",
                                     "has_license_key")


class ObsoleteContextResultTests(unittest.TestCase):
    """The four ContextResult members that say what happened to the sealed
    result are obsolete, because RedeemResult.status says it. Each keeps
    its value and still works, with a DeprecationWarning when read by
    name."""

    OBSOLETE = {
        "EXPIRED": ("expired", "RedeemStatus.EXPIRED"),
        "REPLAYED": ("replayed", "RedeemStatus.REPLAYED"),
        "UNREADABLE": ("unreadable", "RedeemStatus.UNREADABLE"),
        "UNCONFIRMED": ("unconfirmed", "RedeemStatus.UNCONFIRMED"),
    }

    def test_each_obsolete_member_warns_and_keeps_its_value(self):
        for name, (value, replacement) in self.OBSOLETE.items():
            with self.subTest(name=name):
                with warnings.catch_warnings(record=True) as caught:
                    warnings.simplefilter("always")
                    member = getattr(ContextResult, name)
                self.assertEqual(value, member.value)
                self.assertIs(ContextResult(value), member)
                self.assertEqual(1, len(caught))
                self.assertIs(DeprecationWarning, caught[0].category)
                message = str(caught[0].message)
                self.assertIn("ContextResult." + name + " is obsolete",
                              message)
                self.assertIn(replacement, message)

    def test_the_warning_points_at_the_caller(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            ContextResult.EXPIRED
        self.assertEqual(1, len(caught))
        self.assertEqual(
            os.path.normcase(os.path.realpath(__file__)),
            os.path.normcase(os.path.realpath(caught[0].filename)))

    def test_the_other_members_and_lookups_give_no_warning(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            ContextResult.VERIFIED
            ContextResult.MISMATCH
            ContextResult.NO_CONTEXT
            ContextResult.NOT_CHECKABLE
            ContextResult.MISCONFIGURED
            ContextResult.INVALID_DATE
            ContextResult("expired")
            ContextResult["REPLAYED"]
            members = list(ContextResult)
        self.assertEqual([], [str(w.message) for w in caught])
        self.assertEqual(10, len(members))

    def test_the_cloud_still_writes_the_obsolete_words_to_context(self):
        transport = FakeTransport(
            {"id/redeem": (200, '{"context":"replayed",'
                                '"status":"replayed"}')})
        client = DidClient(RESOURCE, LICENCE, ENDPOINT, transport=transport)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            result = run(client.redeem(signed_fod_id(Crypto.new()), "s"))
        self.assertEqual([], [str(w.message) for w in caught])
        self.assertEqual("replayed", result.context.value)
        self.assertIs(RedeemStatus.REPLAYED, result.status)


class CloudVerifyHumanConfidenceTests(unittest.TestCase):
    """The verify endpoint now adds the Human Confidence Value a 51Did
    carries, or the reason it is left out, for a 51Did whose signature
    verifies. verify still answers a bool and sends no licence key, and
    verify_detailed sends the licence key in a header and reads the
    Value."""

    VERIFIED_WITH_VALUE = '{"valid":true,"humanConfidence":"Medium"}'
    VERIFIED_WITHOUT_VALUE = json.dumps(
        {"valid": True,
         "humanConfidenceNullReason": HUMAN_CONFIDENCE_NULL_REASON})

    def setUp(self):
        self.transport = FakeTransport()
        self.client = DidClient(RESOURCE, LICENCE, ENDPOINT,
                                transport=self.transport)
        self.fod_id = signed_fod_id(Crypto.new())

    def test_verify_reads_the_new_answers_as_it_reads_today_s(self):
        for body in (self.VERIFIED_WITH_VALUE, self.VERIFIED_WITHOUT_VALUE):
            with self.subTest(body=body):
                self.transport.answers["id/verify/"] = (200, body)
                self.assertIs(True, run(self.client.verify(self.fod_id)))

    def test_verify_sends_no_licence_key(self):
        self.transport.answers["id/verify/"] = (200, self.VERIFIED_WITH_VALUE)
        run(self.client.verify(self.fod_id))
        request = self.transport.last()
        self.assertIsNone(request.get_header("X-51d-license-key"))
        self.assertNotIn(LICENCE, request.full_url)

    def test_verify_detailed_sends_the_licence_key_in_a_header(self):
        self.transport.answers["id/verify/"] = (200, self.VERIFIED_WITH_VALUE)
        run(self.client.verify_detailed(self.fod_id))
        request = self.transport.last()
        self.assertEqual("GET", request.get_method())
        self.assertEqual(LICENCE, request.get_header("X-51d-license-key"))
        # Never in the URL, because a query string is written to access
        # logs.
        self.assertNotIn(LICENCE, request.full_url)
        parsed = urllib.parse.urlparse(request.full_url)
        self.assertEqual("/api/v4/id/verify/" + RESOURCE, parsed.path)

    def test_verify_detailed_without_a_licence_key_sends_none(self):
        client = DidClient(RESOURCE, endpoint=ENDPOINT,
                           transport=self.transport)
        self.transport.answers["id/verify/"] = (
            200, self.VERIFIED_WITHOUT_VALUE)
        answer = run(client.verify_detailed(self.fod_id))
        self.assertIsNone(
            self.transport.last().get_header("X-51d-license-key"))
        self.assertEqual(CloudVerification(
            True, None, HUMAN_CONFIDENCE_NULL_REASON), answer)

    def test_verify_detailed_reads_the_value(self):
        self.transport.answers["id/verify/"] = (200, self.VERIFIED_WITH_VALUE)
        self.assertEqual(
            CloudVerification(True, HumanConfidenceValue.MEDIUM, None,
                              "Medium"),
            run(self.client.verify_detailed(self.fod_id)))

    def test_verify_detailed_reads_an_unknown_value_as_absent(self):
        # The word is kept as sent where it is a string.
        for word, raw in (("Highest", "Highest"), ("", ""), (7, None)):
            with self.subTest(word=word):
                self.transport.answers["id/verify/"] = (
                    200, json.dumps({"valid": True, "humanConfidence": word}))
                self.assertEqual(
                    CloudVerification(True, HumanConfidenceValue.ABSENT,
                                      None, raw),
                    run(self.client.verify_detailed(self.fod_id)))

    def test_verify_and_redeem_read_the_fields_the_same_way(self):
        for fields in ({"humanConfidence": "High"},
                       {"humanConfidence": "low"},
                       {"humanConfidence": "Highest"},
                       {"humanConfidence": 7},
                       {"humanConfidence": None},
                       {"humanConfidenceNullReason":
                        HUMAN_CONFIDENCE_NULL_REASON},
                       {"humanConfidenceNullReason": 7},
                       {}):
            with self.subTest(fields=fields):
                self.transport.answers["id/verify/"] = (
                    200, json.dumps(dict(fields, valid=True)))
                verified = run(self.client.verify_detailed(self.fod_id))
                self.transport.answers["id/redeem"] = (
                    200, json.dumps(dict(fields, status="success",
                                         context="verified")))
                redeemed = run(self.client.redeem(
                    self.fod_id, "sealed-result", "abc"))
                self.assertEqual(
                    (redeemed.human_confidence,
                     redeemed.human_confidence_raw,
                     redeemed.human_confidence_null_reason),
                    (verified.human_confidence,
                     verified.human_confidence_raw,
                     verified.human_confidence_null_reason))

    def test_verify_detailed_reads_a_missing_value_as_none(self):
        # Told apart from an unknown word: no field means no Value, with
        # the cloud's reason where it gave one.
        for body, reason in (
                (self.VERIFIED_WITHOUT_VALUE, HUMAN_CONFIDENCE_NULL_REASON),
                ('{"valid":true,"humanConfidence":null}',
                 NEITHER_MEMBER_REASON)):
            with self.subTest(body=body):
                self.transport.answers["id/verify/"] = (200, body)
                self.assertEqual(
                    CloudVerification(True, None, reason),
                    run(self.client.verify_detailed(self.fod_id)))

    def test_verify_detailed_reads_today_s_answers(self):
        # A cloud from before the Value sends neither field, and the
        # package says so.
        self.transport.answers["id/verify/"] = (200, '{"valid":true}')
        self.assertEqual(CloudVerification(True, None,
                                           NEITHER_MEMBER_REASON),
                         run(self.client.verify_detailed(self.fod_id)))
        self.assertEqual(NEITHER_MEMBER_REASON, NO_HUMAN_CONFIDENCE_REASON)
        self.transport.answers["id/verify/"] = (400, '{"valid":false}')
        self.assertEqual(CloudVerification(False),
                         run(self.client.verify_detailed(self.fod_id)))

    def test_verify_detailed_raises_what_verify_raises(self):
        self.transport.answers["id/verify/"] = (
            400, '{"errors":["Value for 51did is not a 51Did this service '
                 'issued."]}')
        with self.assertRaises(DidArgumentError):
            run(self.client.verify_detailed(self.fod_id))
        self.transport.answers["id/verify/"] = (500, "boom")
        with self.assertRaises(DidClientError):
            run(self.client.verify_detailed(self.fod_id))


class OpenerTransportTests(unittest.TestCase):
    """An urllib opener is accepted as the transport, with a non-2xx
    answer read from the HTTPError rather than raised."""

    def test_opener_answers_are_read_whatever_the_status(self):
        class Response:
            def __init__(self, status, body):
                self.status = status
                self._body = body

            def read(self):
                return self._body

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        class Opener:
            def __init__(self):
                self.calls = []

            def open(self, request, timeout=None):
                self.calls.append(request)
                if "id/verify/" in request.full_url:
                    raise urllib.error.HTTPError(
                        request.full_url, 400, "Bad Request", {},
                        _Bytes(b'{"valid":false}'))
                return Response(200, b'{"valid":true}')

        class _Bytes:
            def __init__(self, data):
                self._data = data

            def read(self):
                return self._data

            def close(self):
                pass

        opener = Opener()
        client = DidClient(RESOURCE, endpoint=ENDPOINT, transport=opener)
        self.assertFalse(run(client.verify(
            signed_fod_id(Crypto.new()).as_base64_url())))
        self.assertEqual(1, len(opener.calls))


class TransportContractTests(unittest.TestCase):
    """An injected callable must be an async one. A plain callable that
    answers a tuple is refused by name, so the mistake is named rather
    than failing on the await."""

    def test_plain_callable_transport_is_refused(self):
        def blocking_transport(request):
            return 200, b'{"valid":true}'

        client = DidClient(RESOURCE, endpoint=ENDPOINT,
                           transport=blocking_transport)
        with self.assertRaises(TypeError) as raised:
            run(client.verify(signed_fod_id(Crypto.new())))
        self.assertIn("async callable", str(raised.exception))


class DefaultTransportTests(unittest.TestCase):
    """With no transport injected the client opens the request with
    urllib on a worker thread, passing the timeout it was given. urlopen
    is replaced for the test so nothing leaves the machine."""

    def test_default_transport_opens_with_the_timeout(self):
        class Response:
            status = 200

            def read(self):
                return b'{"valid":true}'

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        calls = []

        def fake_open(opener, request, timeout=None):
            calls.append((request, timeout, threading.current_thread()))
            return Response()

        client = DidClient(RESOURCE, endpoint=ENDPOINT, timeout=7.5)
        # asyncio.run drives the loop on the calling thread, so this is
        # the loop's thread.
        loop_thread = threading.current_thread()
        with mock.patch.object(urllib.request.OpenerDirector, "open",
                               fake_open):
            self.assertTrue(run(client.verify(signed_fod_id(Crypto.new()))))
        self.assertEqual(1, len(calls))
        request, timeout, thread = calls[0]
        self.assertEqual("GET", request.get_method())
        self.assertTrue(request.full_url.startswith(ENDPOINT + "id/verify/"))
        self.assertEqual(7.5, timeout)
        # Blocking I/O kept off the event loop's thread.
        self.assertIsNot(loop_thread, thread)


class MalformedIdentifierTests(unittest.TestCase):
    """A malformed identifier is refused by the offline surfaces before
    any key is fetched, and the parser's answer is separate from the
    client's guard on obviously oversized text."""

    def setUp(self):
        self.schedule = KeySchedule()
        self.transport = FakeTransport({"id/key/": (200, self.schedule.json())})
        self.client = DidClient(RESOURCE, LICENCE, ENDPOINT,
                                transport=self.transport)
        self.date = self.schedule.start(1) + timedelta(days=2)
        self.crypto = self.schedule.crypto(1)

    def malformed(self):
        """Text the parser refuses, one case per kind of refusal: not
        base64, an absent envelope marker, a truncated envelope, and an
        envelope whose payload is too short for its type."""
        raw = signed_fod_id(self.crypto, date=self.date).as_byte_array()
        short = envelope_bytes(
            self.crypto, random_payload()[:-1], date=self.date)
        return (
            "not-a-51did!!",
            "AA",
            FodId.to_base64_url(base64.b64encode(raw[:6]).decode()),
            FodId.to_base64_url(base64.b64encode(short).decode()),
        )

    def test_offline_surfaces_refuse_malformed_text_before_any_key_fetch(
            self):
        for text in self.malformed():
            for call in (self.client.verify_signature,
                         self.client.verify_signature_detailed,
                         self.client.public_key_for):
                with self.assertRaises((OwidError, ValueError), msg=text):
                    run(call(text))
        self.assertEqual(0, len(self.transport.requests))

    def test_parser_names_the_reason_before_the_client_is_asked(self):
        expected = (FodIdParseStatus.INVALID_BASE64,
                    FodIdParseStatus.ABSENT_NODE,
                    FodIdParseStatus.UNEXPECTED_END,
                    FodIdParseStatus.INVALID_TYPE_PAYLOAD_LENGTH)
        for text, status in zip(self.malformed(), expected):
            result = FodId.try_from_base64(text)
            self.assertFalse(result.ok, text)
            self.assertIsNone(result.value)
            self.assertIs(status, result.status)
        self.assertEqual(0, len(self.transport.requests))

    def test_cloud_surfaces_refuse_malformed_text_before_any_transport(
            self):
        for text in self.malformed():
            with self.assertRaises(DidArgumentError, msg=text) as raised:
                run(self.client.verify(text))
            self.assertIsInstance(raised.exception, ValueError)
            # Refused here, so there is no cloud status to carry.
            self.assertIsNone(raised.exception.status_code)
            with self.assertRaises(DidArgumentError, msg=text):
                run(self.client.redeem(text, "sealed-result", "abc"))
        self.assertEqual(0, len(self.transport.requests))

    def test_cloud_surface_refusal_names_the_parse_status(self):
        expected = (FodIdParseStatus.INVALID_BASE64,
                    FodIdParseStatus.ABSENT_NODE,
                    FodIdParseStatus.UNEXPECTED_END,
                    FodIdParseStatus.INVALID_TYPE_PAYLOAD_LENGTH)
        for text, status in zip(self.malformed(), expected):
            with self.assertRaises(DidArgumentError) as raised:
                run(self.client.redeem(text, "sealed-result", "abc"))
            self.assertIn(status.value, str(raised.exception))
        self.assertEqual(0, len(self.transport.requests))

    def test_tampered_signature_parses_then_verifies_as_signature(self):
        raw = bytearray(
            signed_fod_id(self.crypto, date=self.date).as_byte_array())
        raw[-1] ^= 0xFF
        result = FodId.try_from_byte_array(bytes(raw))
        self.assertTrue(result.ok)
        check = run(self.client.verify_signature_detailed(result.value))
        self.assertFalse(check.valid)
        self.assertEqual(SignatureReason.SIGNATURE, check.reason)

    def test_no_key_for_the_date_is_not_reported_as_a_bad_signature(self):
        before = self.schedule.start(0) - timedelta(days=30)
        check = run(self.client.verify_signature_detailed(
            signed_fod_id(self.crypto, date=before)))
        self.assertFalse(check.valid)
        self.assertEqual(SignatureReason.NO_KEY, check.reason)
        self.assertNotEqual(SignatureReason.SIGNATURE, check.reason)

    def test_key_fetch_failure_is_an_error_not_a_verdict(self):
        self.transport.answers["id/key/"] = urllib.error.URLError(
            "no route to host")
        with self.assertRaises(OSError):
            run(self.client.verify_signature(
                signed_fod_id(self.crypto, date=self.date)))
        self.transport.answers["id/key/"] = (500, "boom")
        with self.assertRaises(DidClientError):
            run(self.client.verify_signature_detailed(
                signed_fod_id(self.crypto, date=self.date)))

    def test_oversized_text_is_the_client_guard_not_a_parse_status(self):
        # The parser has no size limit of its own and answers the oversized
        # text with an ordinary result, whilst the client refuses the same
        # text as an argument failure before parsing it or fetching a key.
        text = "A" * 5000
        result = FodId.try_from_base64(text)
        self.assertFalse(result.ok)
        self.assertIsInstance(result.status, FodIdParseStatus)
        with self.assertRaises(ValueError):
            run(self.client.verify_signature(text))
        self.assertEqual(0, len(self.transport.requests))


def texts_of(error):
    """Every text an exception holds, with those it came from."""
    texts = []
    seen = []
    left = [error]
    while left:
        one = left.pop()
        if one is None or one in seen:
            continue
        seen.append(one)
        texts += [str(one), repr(one), repr(one.args), repr(vars(one)),
                  repr(getattr(one, "object", None))]
        left += [one.__cause__, one.__context__,
                 getattr(one, "reason", None)]
        left = [each for each in left if isinstance(each, BaseException)]
    return texts


class ErrorsHoldNoKeyTests(unittest.TestCase):
    """The errors the client raises, their bodies included, with ``(hidden)``
    for the License Key, the sealed result, and the transaction. See
    https://github.com/51Degrees/specifications/blob/271ef886c4226a7de9f4cb85fb65b75007e559fa/pipeline-specification/features/human-confidence.md#what-a-package-never-exposes
    """

    LICENCE_KEY = "LK7q9ZxW2mVb4Rt8"
    # With the two characters .NET's JSON writer escapes by default, so a
    # body can hold the value in a form other than its own.
    SEALED = "Sx3+Jd/Wq8Np5Lk="
    TRANSACTION = "Tz6Hc1Ye0Gu9Fo2P"
    STATUSES = (400, 401, 404, 500)

    def setUp(self):
        # Python prepares its own expressions for a URL on the first request.
        urllib.request.Request(ENDPOINT)
        self.transport = FakeTransport()
        self.client = DidClient(RESOURCE, self.LICENCE_KEY, ENDPOINT,
                                transport=self.transport)
        self.fod_id = signed_fod_id(Crypto.new())

    @staticmethod
    def sent(request):
        """The licence key, sealed result and transaction the request
        carried, in that order, whether in the form or the header."""
        form = form_of(request) if request.data else {}
        return [value for value in (
            form.get("license") or request.get_header("X-51d-license-key"),
            form.get("sealedResult"), form.get("transaction")) if value]

    def echo(self, status, shape):
        def answer(request):
            values = self.sent(request)
            if shape == "errors":
                body = json.dumps({"errors": [
                    "Invalid license key(s) supplied: '{0}'".format(value)
                    for value in values]})
            elif shape == "escaped":
                body = json.dumps({"errors": values}).replace(
                    "+", "\\u002B").replace("/", "\\u002F")
            elif shape == "other json":
                body = json.dumps({"message": " ".join(values),
                                   "values": values})
            else:
                body = "Refused " + " ".join(values)
            return status, body.encode("utf-8")
        return answer

    SHAPES = ("errors", "escaped", "other json", "text")

    def raised(self, call):
        records = []
        handler = logging.Handler(logging.DEBUG)
        handler.emit = records.append
        root = logging.getLogger()
        level = root.level
        root.addHandler(handler)
        root.setLevel(logging.DEBUG)
        try:
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                with self.assertRaises(DidClientError) as raised:
                    run(call())
        finally:
            root.removeHandler(handler)
            root.setLevel(level)
        texts = [str(raised.exception), repr(raised.exception),
                 str(raised.exception.body)]
        texts += [str(arg) for arg in raised.exception.args]
        texts += [record.getMessage() for record in records]
        texts += [str(warning.message) for warning in caught]
        return raised.exception, texts

    def assert_no_part(self, texts, values):
        # Every run of four characters of a value counts as a part of it,
        # the last four included.
        for value in values:
            for start in range(len(value) - 3):
                part = value[start:start + 4]
                for text in texts:
                    self.assertNotIn(part, text)

    def test_redeem_errors_hold_no_key_sealed_result_or_transaction(self):
        values = (self.LICENCE_KEY, self.SEALED, self.TRANSACTION)
        for status in self.STATUSES:
            for shape in self.SHAPES:
                with self.subTest(status=status, shape=shape):
                    self.transport.answers["id/redeem"] = self.echo(
                        status, shape)
                    error, texts = self.raised(lambda: self.client.redeem(
                        self.fod_id, self.SEALED, self.TRANSACTION))
                    self.assertEqual(list(values),
                                     self.sent(self.transport.last()))
                    self.assertEqual(status, error.status_code)
                    self.assert_no_part(texts, values)

    def test_verify_errors_hold_no_key(self):
        for status in self.STATUSES:
            for shape in self.SHAPES:
                with self.subTest(status=status, shape=shape):
                    self.transport.answers["id/verify/"] = self.echo(
                        status, shape)
                    error, texts = self.raised(
                        lambda: self.client.verify_detailed(self.fod_id))
                    self.assertEqual([self.LICENCE_KEY],
                                     self.sent(self.transport.last()))
                    self.assertEqual(status, error.status_code)
                    self.assert_no_part(texts, (self.LICENCE_KEY,))

    def test_each_key_of_several_is_hidden_in_any_letter_case(self):
        client = DidClient(RESOURCE, "FIRSTKEY1,SECONDKEY2", ENDPOINT,
                           transport=self.transport)
        for status in self.STATUSES:
            for sent in ("FIRSTKEY1", "secondkey2", "firstkey1%2csecondkey2"):
                body = json.dumps({"errors": ["Refused " + sent]})
                self.transport.answers["id/redeem"] = (status, body)
                self.transport.answers["id/verify/"] = (status, body)
                for call in (
                        lambda: client.redeem(self.fod_id, self.SEALED),
                        lambda: client.verify_detailed(self.fod_id)):
                    with self.subTest(status=status, sent=sent):
                        _, texts = self.raised(call)
                        self.assertIn("Refused (hidden)", texts[0])
                        for text in texts:
                            self.assertNotIn("key1", text.lower())
                            self.assertNotIn("key2", text.lower())

    def refused(self, sealed, errors, status=400):
        """The error of a redeem call the cloud answers with ``errors``."""
        self.transport.answers["id/redeem"] = (
            status, json.dumps({"errors": errors}))
        with self.assertRaises(DidClientError) as raised:
            run(self.client.redeem(self.fod_id, sealed))
        return raised.exception

    def test_a_sealed_result_of_letters_or_plus_signs_is_hidden(self):
        for name, sealed in (
                ("letters", "Ab1." * 250),
                ("plus signs", "+" * 1000)):
            with self.subTest(name):
                error = self.refused(sealed, [
                    "Refused " + self.LICENCE_KEY + " and " + sealed
                    + " end"])
                # The rest of the message is kept.
                self.assertTrue(
                    str(error) == "Refused (hidden) and (hidden) end")

    def test_a_sealed_result_beside_a_text_close_to_it_is_hidden(self):
        for name, sealed, almost in NEAR:
            with self.subTest(name):
                text = " ".join(
                    ("Refused", self.LICENCE_KEY, "and", sealed, almost))
                self.assertEqual(
                    "Refused (hidden) and (hidden) " + almost,
                    str(self.refused(sealed, [text])))

    def test_a_sealed_result_is_hidden_beside_other_strings(self):
        sealed = "b" * 100
        entries = ["entry %d" % index for index in range(20)]
        self.assertEqual(
            " ".join(entries + ["(hidden)", "(hidden)"]),
            str(self.refused(sealed, entries + [self.LICENCE_KEY, sealed])))

    def test_what_replaced_the_key_is_not_searched(self):
        for sealed in ("hidden", "hid", "n)"):
            for status in self.STATUSES:
                with self.subTest(sealed=sealed, status=status):
                    error = self.refused(
                        sealed, ["Refused " + self.LICENCE_KEY + "."], status)
                    self.assertEqual({"errors": ["Refused (hidden)."]},
                                     json.loads(error.body))
                    self.assertIn("Refused (hidden).", str(error))

    def test_the_error_is_the_same_for_every_value_that_overlaps_the_key(
            self):
        before = "Sorry, but this call was refused. The key is "
        after = " for this account, sorry"
        shown = before + "(hidden)" + after
        for sealed in (self.LICENCE_KEY[-1] + after, "x" + after,
                       before + self.LICENCE_KEY[0], before + "x",
                       before + self.LICENCE_KEY[:5]):
            with self.subTest(sealed=sealed):
                error = self.refused(
                    sealed, [before + self.LICENCE_KEY + after])
                self.assert_no_part([str(error), error.body],
                                    (self.LICENCE_KEY,))
                self.assertEqual(shown, str(error))
                self.assertEqual([shown], json.loads(error.body)["errors"])

    def test_a_400_that_is_json_only_once_the_key_is_hidden(self):
        client = DidClient(RESOURCE, 'KEY"QUOTED', ENDPOINT,
                           transport=self.transport)
        self.transport.answers["id/verify/"] = (
            400, '{"errors": ["Refused KEY"QUOTED."]}')
        with self.assertRaises(DidArgumentError) as raised:
            run(client.verify_detailed(self.fod_id))
        self.assertEqual("Refused (hidden).", str(raised.exception))
        self.assertEqual('{"errors": ["Refused (hidden)."]}',
                         raised.exception.body)

    def test_a_key_with_a_line_break_is_hidden_in_the_error(self):
        # Nothing listens here, and the header is refused before it matters.
        for key in ("FIRSTKEY1\n", "FIRSTKEY1\nSECONDKEY2",
                    "FIRSTKEY1\r\x01\xe9'\"\\SECONDKEY2"):
            with self.subTest(key=key):
                client = DidClient(RESOURCE, key, "http://127.0.0.1:9/")
                with self.assertRaises(Exception) as raised:
                    run(client.verify_detailed(self.fod_id))
                self.assertIsInstance(raised.exception, ValueError)
                for text in texts_of(raised.exception):
                    self.assertNotIn("FIRSTKEY1", text)
                    self.assertNotIn("SECONDKEY2", text)

    def test_an_answer_that_worked_hides_the_key(self):
        for key, sent in ((self.LICENCE_KEY, '"\\u004ck7q9ZxW2mVb4Rt8"'),
                          ("123456789012", "123456789012")):
            with self.subTest(sent=sent):
                client = DidClient(RESOURCE, key, ENDPOINT,
                                   transport=self.transport)
                name = '"' + sent.strip('"') + '"'
                self.transport.answers["id/redeem"] = (200, (
                    '{"status": KEY, "context": KEY, "factors": {KEY: "match"}'
                    ', "humanConfidence": null, "humanConfidenceNullReason": '
                    'KEY, "note": ' + sent + '}').replace("KEY", name))
                self.transport.answers["id/verify/"] = (200, (
                    '{"valid": true, "humanConfidence": null, '
                    '"humanConfidenceNullReason": KEY}').replace("KEY", name))
                redeemed = run(client.redeem(self.fod_id, self.SEALED))
                verified = run(client.verify_detailed(self.fod_id))
                self.assertEqual("(hidden)", json.loads(redeemed.raw)["note"])
                self.assertEqual("(hidden)", redeemed.status_raw)
                self.assertEqual(["(hidden)"], list(redeemed.factors))
                self.assertEqual(
                    "(hidden)", verified.human_confidence_null_reason)
                self.assert_no_part(
                    [redeemed.raw, repr(redeemed), repr(vars(redeemed)),
                     repr(verified)], (key, "k7q9ZxW2mVb4Rt8"))

    def test_the_null_reason_of_a_redemption_has_no_value_the_call_sent(self):
        answer = {"status": "success", "context": "verified",
                  "humanConfidence": None, "otherNullReason": "%s %s",
                  "humanConfidenceNullReason": "No %s, %s, and %s.",
                  "note": "%s %s"}
        sent = (self.SEALED, self.TRANSACTION)
        reason = answer["humanConfidenceNullReason"]
        given = {name: value % sent if value and "%s %s" in value else value
                 for name, value in answer.items()}
        self.transport.answers["id/redeem"] = \
            self.transport.answers["hc/redeem"] = (200, json.dumps({
                **given,
                "humanConfidenceNullReason": reason % (
                    *sent, self.LICENCE_KEY)}))
        client = DidClient(RESOURCE, self.LICENCE_KEY, ENDPOINT,
                           transport=self.transport)
        other = HumanConfidenceClient(self.LICENCE_KEY, ENDPOINT,
                                      transport=self.transport)
        shown = reason % (("(hidden)",) * 3)
        redeemed = run(client.redeem(self.fod_id, *sent))
        self.assertEqual(shown, redeemed.human_confidence_null_reason)
        for result in (redeemed, run(other.redeem(*sent))):
            # All else is as it came.
            self.assertEqual(
                {**given, "humanConfidenceNullReason": shown},
                json.loads(result.raw))
        body = self.transport.answers["id/redeem"][1]
        self.transport.answers["id/redeem"] = \
            self.transport.answers["hc/redeem"] = (503, body)
        for result in (run(client.redeem(self.fod_id, *sent)),
                       run(other.redeem(*sent))):
            self.assertEqual(
                {**given, "humanConfidenceNullReason": shown},
                json.loads(result.raw))

    def test_an_answer_that_cannot_be_read_has_no_value_in_its_error(self):
        class Status:
            """A status that fails where it is read."""

            def __int__(self):
                raise own

        text = " ".join((self.LICENCE_KEY, self.SEALED, self.TRANSACTION))
        own = ValueError("no status for " + text)

        async def send(request):
            return status, b"{}"

        client = DidClient(RESOURCE, self.LICENCE_KEY, ENDPOINT,
                           transport=send)
        for status in (Status(), "no status for " + text):
            with self.subTest(status=type(status)), \
                    self.assertRaises(ValueError) as raised:
                run(client.redeem(self.fod_id, self.SEALED, self.TRANSACTION))
            self.assertIn("no status for (hidden) (hidden) (hidden)",
                          str(raised.exception))
            if isinstance(status, Status):
                self.assertIs(own, raised.exception)

    def test_the_resource_key_stays_in_the_callers_own_error(self):
        async def send(request):
            raise ValueError("no route for " + RESOURCE)

        client = DidClient(RESOURCE, self.LICENCE_KEY, ENDPOINT,
                           transport=send)
        with self.assertRaises(ValueError) as raised:
            run(client.redeem(self.fod_id, self.SEALED, self.TRANSACTION))
        self.assertEqual("no route for " + RESOURCE, str(raised.exception))

    def test_a_failure_of_the_callers_transport_has_no_value_in_its_message(
            self):
        def text_of(request):
            return "cannot send " + (request.data or b"").decode()

        for make in (ValueError, urllib.error.URLError,
                     lambda text: ConnectionError(5, text)):
            async def send(request):
                failure.append(make(text_of(request)))
                failure[0].request = request
                failure[0].__cause__ = cause
                raise failure[0]

            class Opener:
                def open(self, request, timeout=None):
                    asyncio.run(send(request))

            for transport in (send, Opener()):
                failure, cause = [], ValueError("cannot reach the server")
                client = DidClient(RESOURCE, self.LICENCE_KEY, ENDPOINT,
                                   transport=transport)
                with self.subTest(make=make, transport=type(transport)), \
                        self.assertRaises(Exception) as raised:
                    run(client.redeem(self.fod_id, self.SEALED,
                                      self.TRANSACTION))
                error = raised.exception
                self.assertIs(failure[0], error)
                self.assertIn("license=(hidden)", str(error))
                self.assertNotIn(self.LICENCE_KEY, str(error))
                for value in (self.LICENCE_KEY, self.SEALED,
                              self.TRANSACTION):
                    self.assertNotIn(
                        urllib.parse.quote_plus(value), str(error))
                self.assertIn("transaction=(hidden)", str(error))
                self.assertIn("sealedResult=(hidden)", str(error))
                self.assertIn(self.LICENCE_KEY, error.request.data.decode())
                self.assertIs(cause, error.__cause__)

    def test_a_failure_keeps_its_type_whatever_the_sealed_result_is(self):
        for sealed in ("e", "d", "5", "Error", "hidden"):
            for own in (asyncio.CancelledError(), KeyboardInterrupt(),
                        asyncio.TimeoutError("timed out"),
                        ConnectionResetError(104, "reset by peer")):
                async def send(request):
                    raise own

                own.code = "E_5 hidden"
                client = DidClient(RESOURCE, self.LICENCE_KEY, ENDPOINT,
                                   transport=send)
                with self.subTest(sealed=sealed, kind=type(own)):
                    # Not through asyncio.run, which ends on an interrupt.
                    call = client.redeem(self.fod_id, sealed)
                    with self.assertRaises(BaseException) as raised:
                        call.send(None)
                    self.assertIs(own, raised.exception)
                    self.assertEqual("E_5 hidden", own.code)
                    if isinstance(own, ConnectionResetError):
                        self.assertEqual(104, own.errno)

    def test_a_cancelled_call_stays_cancelled(self):
        async def send(request):
            await asyncio.sleep(3600)

        client = DidClient(RESOURCE, self.LICENCE_KEY, ENDPOINT,
                           transport=send)

        async def cancelled():
            task = asyncio.ensure_future(client.redeem(self.fod_id, "e"))
            await asyncio.sleep(0)
            task.cancel()
            await asyncio.wait([task])
            return task.cancelled()

        self.assertTrue(run(cancelled()))

    def test_a_failure_without_the_values_is_the_callers_own(self):
        own = OSError(5, "no route")

        async def send(request):
            raise own

        client = DidClient(RESOURCE, self.LICENCE_KEY, ENDPOINT,
                           transport=send)
        with self.assertRaises(OSError) as raised:
            run(client.redeem(self.fod_id, self.SEALED))
        self.assertIs(own, raised.exception)
        self.assertEqual((5, "no route"), own.args)

    def test_a_value_that_cannot_be_encoded_is_hidden_in_the_error(self):
        with self.assertRaises(ValueError) as raised:
            run(self.client.redeem(self.fod_id, self.SEALED + "\ud800"))
        self.assert_no_part(texts_of(raised.exception), (self.SEALED,))

    def test_a_message_without_the_values_is_kept(self):
        self.transport.answers["id/redeem"] = (
            400, '{"errors":["\'zzz\' is not a valid Base64-encoded 51Did."]}')
        with self.assertRaises(DidArgumentError) as raised:
            run(self.client.redeem(self.fod_id, self.SEALED,
                                   self.TRANSACTION))
        self.assertEqual("'zzz' is not a valid Base64-encoded 51Did.",
                         str(raised.exception))
        self.assertEqual(
            '{"errors":["\'zzz\' is not a valid Base64-encoded 51Did."]}',
            raised.exception.body)


class RedirectTests(unittest.TestCase):
    """No call follows a redirect, whatever credential it carries. A
    redirect is a failure whose error names the endpoint and the status
    code and holds no credential, sealed result or transaction, and the
    server it points to receives nothing. The client uses its default
    transport against stand-in servers on local ports."""

    SEALED = "sealed-result-value-0123"
    TRANSACTION = "transaction-value-4567"

    def test_no_call_follows_a_redirect(self):
        fod_id = signed_fod_id(Crypto.new())
        for status in (302, 307):
            with RedirectServers(status) as servers:
                endpoint = servers.first_url + "/api/v4/"
                client = DidClient(RESOURCE, LICENCE, endpoint)
                calls = {
                    "public_keys": lambda: client.public_keys(),
                    "verify": lambda: client.verify(fod_id),
                    "verify_detailed": lambda: client.verify_detailed(fod_id),
                    "redeem": lambda: client.redeem(
                        fod_id, self.SEALED, self.TRANSACTION),
                }
                for name, call in calls.items():
                    with self.subTest(status=status, call=name):
                        with self.assertRaises(DidClientError) as raised:
                            run(call())
                        message = str(raised.exception)
                        self.assertIn(endpoint + "id/", message)
                        self.assertIn(str(status), message)
                        self.assertEqual(status,
                                         raised.exception.status_code)
                        for secret in (RESOURCE, LICENCE, self.SEALED,
                                       self.TRANSACTION):
                            self.assertNotIn(secret, message)
                self.assertEqual([], servers.second_requests)

    def test_a_redirect_from_any_transport_is_a_failure(self):
        for status in (301, 302, 303, 307, 308):
            with self.subTest(status=status):
                transport = FakeTransport({"id/verify/": (status, "")})
                client = DidClient(RESOURCE, LICENCE, ENDPOINT,
                                   transport=transport)
                with self.assertRaises(DidClientError) as raised:
                    run(client.verify(signed_fod_id(Crypto.new())))
                self.assertIn(ENDPOINT + "id/verify/", str(raised.exception))
                self.assertIn(str(status), str(raised.exception))
                self.assertNotIn(RESOURCE, str(raised.exception))


if __name__ == "__main__":
    unittest.main()
