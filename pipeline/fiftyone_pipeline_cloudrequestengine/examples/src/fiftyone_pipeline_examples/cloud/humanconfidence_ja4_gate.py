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

# A Human Confidence gate for a host whose TLS terminator or load balancer
# reports the visitor's JA4 and HTTP/2 settings, using only Python's
# standard library and requests. There is no holding page. The server sends
# what it measures to the cloud, and Human Confidence comes straight back.
# Run it, then open http://localhost:5151/products/1
#
#   _51DEGREES_LICENSE_KEY=... _51DEGREES_JA4_HEADER=x-ja4 \
#     _51DEGREES_H2_HEADER=x-h2 python humanconfidence_ja4_gate.py
#
# Environment variables:
#   _51DEGREES_LICENSE_KEY         stays on the server
#   _51DEGREES_JA4_HEADER          the request header holding the JA4
#   _51DEGREES_H2_HEADER           the request header holding the HTTP/2
#                                  settings
#   _51DEGREES_CLOUD_ENDPOINT      the API base, ending /api/v4/
#   _51DEGREES_EXAMPLE_HTTP_PORTS  the port, 5151 unless set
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
# The request headers your TLS terminator or load balancer puts the
# visitor's JA4 and HTTP/2 settings in. Without them the answer has no
# value.
JA4_HEADER = os.environ.get("_51DEGREES_JA4_HEADER", "").lower()
H2_HEADER = os.environ.get("_51DEGREES_H2_HEADER", "").lower()
PORT = int(
    (os.environ.get("_51DEGREES_EXAMPLE_HTTP_PORTS") or "5151").split(",")[0])
VALUES = "derived.humanconfidence,derived.humanconfidencesource"
KEEP_SECONDS = 30 * 60  # ask the cloud again after 30 minutes
MAX_SESSIONS = 10000  # the oldest session makes room for a new one
TIMEOUT_SECONDS = 2  # a slow cloud can't hold up the website longer
MAX_BODY = 16384  # larger than any browser sends, never forwarded
# Headers that are never sent, even when the cloud lists them. protocol and
# the request- names describe the connection and the request, which only the
# server knows. Send the signature headers only if your server verifies Web
# Bot Auth.
DROPPED = ("cookie", "authorization", "proxy-authorization",
           "protocol", "request-method", "request-path", "request-query",
           "id.usage", "id.email", "id.salt",
           "signature", "signature-input", "signature-agent")


def cloud(path, body=None):
    """
    Calls the cloud, with a GET, or a POST of the form body when there is
    one. Returns the JSON answer, or None for an error status or an answer
    that isn't JSON. Raises requests.RequestException only when the cloud
    can't be reached or doesn't answer in 2 seconds.
    """
    if body is None:
        response = requests.get(CLOUD + path, timeout=TIMEOUT_SECONDS)
    else:
        response = requests.post(
            CLOUD + path, data=body, timeout=TIMEOUT_SECONDS,
            headers={"Content-Type": "application/x-www-form-urlencoded"})
    if not 200 <= response.status_code < 300:
        return None
    try:
        return response.json()
    except ValueError:
        return None


# The request headers the cloud uses, read on the first check and kept.
header_names = None


def cloud_headers():
    """
    The names of the request headers the cloud uses. Only these are sent.
    None when the cloud gave no list.
    """
    global header_names
    if header_names is None:
        keys = cloud("evidencekeys")
        if not isinstance(keys, list):
            return None
        header_names = {
            key[7:].lower() for key in keys
            if isinstance(key, str) and key.startswith("header.")}
    return header_names


def visitor(handler):
    """
    The visitor's IP address, JA4 and HTTP/2 settings, as your server sees
    them. Behind a load balancer or CDN, take the address from the header
    yours sets instead.
    """
    return (handler.client_address[0],
            (JA4_HEADER and handler.headers.get(JA4_HEADER)) or None,
            (H2_HEADER and handler.headers.get(H2_HEADER)) or None)


def human_check(handler):
    """
    Asks the cloud for the visitor's Human Confidence. Returns the answer
    to keep in the session. Medium when the cloud can't be reached or
    doesn't answer in time.
    """
    ip, ja4, h2 = visitor(handler)
    answer = "Medium"  # for an error status or an answer that isn't JSON
    try:
        headers = cloud_headers()
        if headers:
            evidence = {}
            for name, value in handler.headers.items():
                if name.lower() in headers:
                    evidence[name.lower()] = value
            for name in DROPPED:
                evidence.pop(name, None)
            # The address of the page before, without its query string.
            if "referer" in evidence:
                evidence["referer"] = evidence["referer"].split("?")[0]
            # Only your TLS terminator's values count, never ones the
            # visitor sends.
            evidence.pop("ja4", None)
            evidence.pop("h2", None)
            if ja4:
                evidence["ja4"] = ja4
            if h2:
                evidence["h2"] = h2
            # The License Key goes in the body, never the URL.
            evidence["license"] = LICENSE
            evidence["values"] = VALUES
            evidence.pop("client-ip", None)
            evidence["client-ip"] = ip  # set last, so no header can replace it
            body = urllib.parse.urlencode(evidence)
            # Larger than any browser sends. Never forwarded, treated as
            # Medium.
            json = cloud("json", body) if len(body) <= MAX_BODY else None
            derived = json.get("derived") if isinstance(json, dict) else None
            if isinstance(derived, dict):
                answer = derived.get("humanconfidence") or "Medium"
    except requests.RequestException as error:
        # The cloud couldn't be reached in time, so the value is Medium.
        print("51Degrees:", type(error).__name__, file=sys.stderr,
              flush=True)
        answer = "Medium"
    if answer == "Low":
        print("Low:", ip, handler.headers.get("User-Agent"), flush=True)
    return {"answer": answer, "until": time.time() + KEEP_SECONDS,
            "ip": ip, "ja4": ja4, "h2": h2}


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


def checked(session, handler):
    """
    The session's answer, if it's still fresh and was given for this IP
    address, JA4 and HTTP/2 settings. Otherwise None, and the session
    counts as unchecked.
    """
    human = session.get("human")
    if (human and human["until"] > time.time() and
            (human["ip"], human["ja4"], human["h2"]) == visitor(handler)):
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


# Printed when the server starts, with links to follow up.
FIND_OUT_MORE = "\n".join([
    "Find out more:",
    "\tPipeline API for Python: "
    "https://github.com/51Degrees/51degrees-python/tree/main/pipeline",
    "\tThis gate, explained: "
    "https://51degrees.com/documentation/_services__cloud__human_confidence.html?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_cloudrequestengine-examples-src-fiftyone_pipeline_examples-cloud-humanconfidence_ja4_gate.py&utm_term=find-out-more-guide",
    "\tHuman Confidence quick start: "
    "https://51degrees.com/documentation/_human_confidence__quickstart.html?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_cloudrequestengine-examples-src-fiftyone_pipeline_examples-cloud-humanconfidence_ja4_gate.py&utm_term=find-out-more-quickstart",
    "\tContact us: "
    "https://51degrees.com/contact-us?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_cloudrequestengine-examples-src-fiftyone_pipeline_examples-cloud-humanconfidence_ja4_gate.py&utm_term=find-out-more-contact",
])


class Gate(BaseHTTPRequestHandler):

    def do_GET(self):
        self.answer()

    def log_message(self, format, *args):
        pass  # only the gate's own lines are printed

    def answer(self):
        self.cookie = None
        session = session_of(self)
        path = urllib.parse.urlsplit(self.path).path

        # Pages for people. Unchecked sessions are checked first.
        if re.fullmatch(r"/products/[^/]+", path):
            human = checked(session, self)
            if not human:
                human = human_check(self)
                session["human"] = human
            if human["answer"] == "High":
                return send(self, 200, "Product page with prices")
            return send(self, 302, "", {
                "Location": "/automated-access" if human["answer"] == "Low"
                else "/challenge"})

        # APIs answer only sessions the gate has let in.
        if re.fullmatch(r"/api/prices/[^/]+", path):
            human = checked(session, self)
            if not human or human["answer"] != "High":
                return send(self, 403, "")
            return send(self, 200, '{"price": 19.99}',
                        {"Content-Type": "application/json"})
        if path == "/challenge":
            return send(self, 200,
                        "Your CAPTCHA, sign-in, or notice goes here.")
        if path == "/automated-access":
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
