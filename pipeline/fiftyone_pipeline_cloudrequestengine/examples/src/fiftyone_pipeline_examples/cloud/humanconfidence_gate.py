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

# A Human Confidence gate in front of a retailer's product pages and price
# API, using only Python's standard library and requests. Run it, then open
# http://localhost:5151/products/1
#
#   _51DEGREES_RESOURCE_KEY=... _51DEGREES_LICENSE_KEY=... \
#     python humanconfidence_gate.py
#
# Environment variables:
#   _51DEGREES_RESOURCE_KEY        goes in the holding page
#   _51DEGREES_LICENSE_KEY         stays on the server, and redeems
#   _51DEGREES_CLOUD_ENDPOINT      the API base, ending /api/v4/
#   _51DEGREES_EXAMPLE_HTTP_PORTS  the port, 5151 unless set
#   _51DEGREES_GA4_MEASUREMENT_ID  your GA4 measurement ID, G-..., to send
#                                  Human Confidence to Google Analytics
#   _51DEGREES_GA4_API_SECRET      a Measurement Protocol API secret for
#                                  that stream, which stays on the server
#   _51DEGREES_GA4_ENDPOINT        GA4's collect address, unless set
import json
import os
import re
import secrets
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests

CLOUD = (os.environ.get("_51DEGREES_CLOUD_ENDPOINT") or
         "https://cloud.51degrees.com/api/v4/").rstrip("/") + "/"
LICENSE = os.environ.get("_51DEGREES_LICENSE_KEY", "")  # stays on the server
RESOURCE = os.environ.get("_51DEGREES_RESOURCE_KEY", "")  # goes in the page
PORT = int(
    (os.environ.get("_51DEGREES_EXAMPLE_HTTP_PORTS") or "5151").split(",")[0])
KEEP_SECONDS = 30 * 60  # check again after 30 minutes
MAX_SESSIONS = 10000  # the oldest session makes room for a new one
TIMEOUT_SECONDS = 2  # a slow cloud can't hold up the website longer
MAX_SEALED = 16384  # larger than any sealed value, never sent
GA4_ID = os.environ.get("_51DEGREES_GA4_MEASUREMENT_ID", "")
GA4_SECRET = os.environ.get("_51DEGREES_GA4_API_SECRET", "")  # server only
# Google's validation server, /debug/mp/collect, answers with what is wrong
# with an event and collects nothing.
GA4_ENDPOINT = (os.environ.get("_51DEGREES_GA4_ENDPOINT") or
                "https://www.google-analytics.com/mp/collect")


def redeem(sealed, transaction):
    """
    Redeems a sealed value with the cloud, for the session's transaction.

    sealed is the sealed value the page sent, and transaction the session's
    transaction value or None. Returns High, Medium or Low. Medium when
    the cloud can't be reached or doesn't answer in 2 seconds.
    """
    # An empty or oversized value is never sent, and counts as Medium. So is
    # a value from a session with no transaction, which can't be tied to it.
    if not sealed or len(sealed.encode()) > MAX_SEALED or not transaction:
        return "Medium"
    try:
        response = requests.post(
            CLOUD + "hc/redeem",
            # The License Key goes in a header, never the URL or the page.
            headers={"X-51D-License-Key": LICENSE},
            # The cloud redeems the value only for the transaction it was
            # made for.
            data={"sealedResult": sealed, "transaction": transaction},
            timeout=TIMEOUT_SECONDS)
    except requests.RequestException:
        # The cloud couldn't be reached in time, so the value is Medium.
        return "Medium"
    # An error status counts as Medium.
    if not 200 <= response.status_code < 300:
        return "Medium"
    try:
        result = response.json()
    except ValueError:
        # An answer that isn't JSON counts as Medium.
        return "Medium"
    # Any status other than success counts as Medium.
    if (isinstance(result, dict) and result.get("status") == "success" and
            result.get("humanConfidence") in ("High", "Medium", "Low")):
        return result["humanConfidence"]
    return "Medium"


def send_to_ga4(answer, client_id, session_id):
    """
    Sends the level to GA4 as the page's own event, fod, through the
    Measurement Protocol, so it joins the visitor's visit. It sends only
    when both GA4 settings are set and the page sent its GA4 client ID.

    answer is High, Medium or Low, and client_id and session_id the page's
    GA4 client ID and session ID, or None.
    """
    if (not GA4_ID or not GA4_SECRET or
            not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", client_id or "")):
        return
    params = {"derived_humanconfidence": answer}
    # The session ID joins the event to the visit the page's tag started.
    if re.fullmatch(r"[0-9]{1,15}", session_id or ""):
        params["session_id"] = int(session_id)
    try:
        response = requests.post(
            GA4_ENDPOINT +
            "?measurement_id=" + urllib.parse.quote(GA4_ID, safe="") +
            "&api_secret=" + urllib.parse.quote(GA4_SECRET, safe=""),
            headers={"Content-Type": "application/json"},
            data=json.dumps({
                "client_id": client_id,
                "events": [{"name": "fod", "params": params}]
            }, separators=(",", ":")),
            timeout=TIMEOUT_SECONDS)
    except requests.RequestException as error:
        # The error's text holds the URL, and so the API secret, so only
        # its kind is logged.
        print("GA4:", type(error).__name__, file=sys.stderr, flush=True)
        return
    # GA4 answers with no body. Its validation server answers with what is
    # wrong with the event, if anything.
    if not 200 <= response.status_code < 300 or response.text:
        print("GA4:", response.status_code, response.text, flush=True)


def holding_page(transaction):
    """
    The page an unchecked session gets. It loads the 51Degrees script with
    the Resource Key and the session's transaction value, posts the sealed
    value to /human-check, with the page's GA4 client ID and session ID when
    GA4 is set up, and reloads.
    """
    # Your Google tag, with no page view for this holding page.
    tag = """<script async src="GTAG"></script>
<script>
window.dataLayer = window.dataLayer || [];
function gtag() { dataLayer.push(arguments); }
gtag('js', new Date());
gtag('config', GA4_ID, { send_page_view: false });
</script>
""".replace("GA4_ID", json.dumps(GA4_ID), 1).replace(
        "GTAG", "https://www.googletagmanager.com/gtag/js?id=" +
        urllib.parse.quote(GA4_ID, safe=""), 1) if GA4_ID else ""
    script = (CLOUD + urllib.parse.quote(RESOURCE, safe="") +
              ".js?transaction=" + urllib.parse.quote(transaction, safe=""))
    return """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>One moment</title></head>
<body><p>One moment, please.</p>
""" + tag + """<script src="SCRIPT"></script>
<script>
var GA4 = GA4_ID;
var sent = false;
function send(value) {
  if (sent) return;
  sent = true;
  var body = 'humanconfidence=' + encodeURIComponent(value || '');
  var posted = false;
  function post() {
    if (posted) return;
    posted = true;
    fetch('/human-check', {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: body
    }).finally(function () { location.reload(); });
  }
  if (!GA4 || typeof gtag === 'undefined') return post();
  // The GA4 client ID and session ID go with the sealed value, so the
  // server's event joins this visit. A blocked tag never answers, so the
  // page posts without them after a second.
  var asked = 0;
  function got(name) {
    return function (id) {
      if (id) body += '&' + name + '=' + encodeURIComponent(id);
      if (++asked === 2) post();
    };
  }
  gtag('get', GA4, 'client_id', got('ga_client_id'));
  gtag('get', GA4, 'session_id', got('ga_session_id'));
  setTimeout(post, 1000);
}
// If the script hasn't completed after 10 seconds, carry on without it.
setTimeout(function () { send(''); }, 10000);
if (typeof fod !== 'undefined') {
  fod.complete(function (data) {
    send(data.derived && data.derived.humanconfidence);
  });
}
</script></body></html>""".replace("GA4_ID", json.dumps(GA4_ID), 1).replace(
        "SCRIPT", script, 1)


# Each session is kept on the server, under a random id in its cookie, the
# oldest first.
sessions = {}
sessions_lock = threading.Lock()


def session_of(handler):
    """
    The request's session, or a new one with a cookie set on the response.
    """
    found = re.search(r"(?:^|;\s*)sid=([0-9a-f]{64})",
                      handler.headers.get("Cookie", ""))
    kept = sessions.get(found.group(1)) if found else None
    if kept is not None:
        return kept
    fresh = secrets.token_hex(32)
    session = {}
    with sessions_lock:
        while len(sessions) >= MAX_SESSIONS:
            del sessions[next(iter(sessions))]
        sessions[fresh] = session
    handler.cookie = f"sid={fresh}; Path=/; HttpOnly; SameSite=Lax"
    return session


def ip_of(handler):
    """
    The visitor's IP address. Behind a load balancer or CDN, take it from
    the header yours sets instead.
    """
    return handler.client_address[0]


def checked(session, handler):
    """
    The session's answer, if it's still fresh and was given for this IP
    address. Otherwise None, and the session counts as unchecked.
    """
    human = session.get("human")
    if (human and human["until"] > time.time() and
            human["ip"] == ip_of(handler)):
        return human
    return None


def send(handler, status, body, headers=None):
    """Sends an answer."""
    data = body.encode()
    handler.send_response(status)
    headers = {"Content-Type": "text/html; charset=utf-8", **(headers or {})}
    if handler.cookie:
        headers["Set-Cookie"] = handler.cookie
    headers["Content-Length"] = str(len(data))
    for name, value in headers.items():
        handler.send_header(name, value)
    handler.end_headers()
    handler.wfile.write(data)


def form_of(handler):
    """Reads a form body of up to 64 KB, or None for a larger one."""
    try:
        length = int(handler.headers.get("Content-Length") or 0)
    except ValueError:
        return None
    if not 0 <= length <= 65536:
        return None
    body = handler.rfile.read(length).decode("utf-8", "replace")
    return urllib.parse.parse_qs(body)


# Printed when the server starts, with links to follow up.
FIND_OUT_MORE = "\n".join([
    "Find out more:",
    "\tPipeline API for Python: "
    "https://github.com/51Degrees/51degrees-python/tree/main/pipeline",
    "\tThis gate, explained: "
    "https://51degrees.com/documentation/_services__cloud__human_confidence.html?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_cloudrequestengine-examples-src-fiftyone_pipeline_examples-cloud-humanconfidence_gate.py&utm_term=find-out-more-guide",
    "\tHuman Confidence quick start: "
    "https://51degrees.com/documentation/_human_confidence__quickstart.html?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_cloudrequestengine-examples-src-fiftyone_pipeline_examples-cloud-humanconfidence_gate.py&utm_term=find-out-more-quickstart",
    "\tContact us: "
    "https://51degrees.com/contact-us?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_cloudrequestengine-examples-src-fiftyone_pipeline_examples-cloud-humanconfidence_gate.py&utm_term=find-out-more-contact",
])


class Gate(BaseHTTPRequestHandler):

    def do_GET(self):
        self.answer()

    def do_POST(self):
        self.answer()

    def log_message(self, format, *args):
        pass  # only the gate's own lines are printed

    def answer(self):
        self.cookie = None
        session = session_of(self)
        path = urllib.parse.urlsplit(self.path).path

        # The holding page posts the sealed value here.
        if self.command == "POST" and path == "/human-check":
            form = form_of(self)
            if form is None:
                return send(self, 413, "")
            sealed = form.get("humanconfidence", [""])[0]
            # Take the transaction value out of the session, so it's used
            # once.
            transaction = session.pop("transaction", None)
            answer = redeem(sealed, transaction)
            if answer == "Low":
                print("Low:", ip_of(self), self.headers.get("User-Agent"),
                      flush=True)
            session["human"] = {"answer": answer,
                                "until": time.time() + KEEP_SECONDS,
                                "ip": ip_of(self)}
            send_to_ga4(answer, form.get("ga_client_id", [None])[0],
                        form.get("ga_session_id", [None])[0])
            return send(self, 204, "")

        # Pages for people. Unchecked sessions get the holding page first.
        if self.command == "GET" and re.fullmatch(r"/products/[^/]+", path):
            human = checked(session, self)
            if not human:
                # A random value ties the sealed value the page gets to this
                # session.
                session.setdefault("transaction", secrets.token_hex(32))
                return send(self, 200, holding_page(session["transaction"]),
                            {"Cache-Control": "no-store"})
            if human["answer"] == "High":
                return send(self, 200, "Product page with prices")
            return send(self, 302, "", {
                "Location": "/automated-access" if human["answer"] == "Low"
                else "/challenge"})

        # APIs answer only sessions the gate has let in.
        if self.command == "GET" and re.fullmatch(r"/api/prices/[^/]+",
                                                  path):
            human = checked(session, self)
            if not human or human["answer"] != "High":
                return send(self, 403, "")
            return send(self, 200, '{"price": 19.99}',
                        {"Content-Type": "application/json"})
        if self.command == "GET" and path == "/challenge":
            return send(self, 200,
                        "Your CAPTCHA, sign-in, or notice goes here.")
        if self.command == "GET" and path == "/automated-access":
            return send(self, 200, "This page is for people. To use our "
                        "prices in software, ask us about a data license.")
        send(self, 404, "Not found")


def main():
    server = ThreadingHTTPServer(("", PORT), Gate)
    print(f"Open http://localhost:{PORT}/products/1", flush=True)
    print(FIND_OUT_MORE, flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
