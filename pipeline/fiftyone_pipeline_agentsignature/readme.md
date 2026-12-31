# Pipeline Agent Signature

![51Degrees](https://raw.githubusercontent.com/51Degrees/51degrees-python/main/.github/images/logo-160.png "Data rewards the curious") **Python Pipeline Agent Signature**

[Developer Documentation](https://51degrees.com/documentation/_pipeline_api__concepts__pipeline_basics.html?utm_source=pypi&utm_medium=package&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_agentsignature&utm_term=pipeline-agent-signature "Developer Documentation")

## Introduction

The Pipeline is a generic web request intelligence and data processing solution with the ability to add a range of 51Degrees and/or custom plug ins (Engines)

## Requirements

* Python 3.10+
* [cryptography](https://pypi.org/project/cryptography/) 41 or later
* [fiftyone_pipeline_core](https://pypi.org/project/fiftyone-pipeline-core/) 4.6.3 or later
* [fiftyone_pipeline_engines](https://pypi.org/project/fiftyone-pipeline-engines/) 4.6.3 or later

## This package fiftyone_pipeline_agentsignature

An automated agent can sign its requests with an HTTP Message Signature
([RFC 9421](https://www.rfc-editor.org/rfc/rfc9421)) under the IETF Web Bot
Auth protocol. The request then carries three headers. `Signature-Input`
lists what the signature covers, `Signature` holds the signature, and
`Signature-Agent` names where the agent publishes its keys.

This package reads those headers from the evidence, finds the agent's key
directory at `/.well-known/http-message-signatures-directory`, and checks the
signature against it. The result is one of five statuses.

| Status | Meaning |
| --- | --- |
| Absent | The request carried neither a `Signature` nor a `Signature-Input` header. An empty header counts as not sent. |
| Invalid | The signature, or a header carrying it, is wrong. |
| Unverified | The signature could not be checked, which is not evidence against the agent. |
| Timeout | The key directory was still being fetched when the wait ran out. The fetch carries on, so a later request from the same agent finds the keys. |
| Verified | The signature checked out against a key the agent publishes. |

A reason code says why, and the agent, key id, algorithm, created and expiry
times and nonce are read from the signature. The result also says whether the
request carries a Web Bot Auth signature, being a `Signature-Input` member
that is an inner list tagged `web-bot-auth` whose label has a byte sequence in
`Signature`, whether or not it checks out.

The evidence keys are `header.signature`, `header.signature-input` and
`header.signature-agent`, with `header.host`, `header.protocol` and the
request line under `server.request-method`, `server.request-path` and
`server.request-query`. In a pipeline, the request line comes from the web
request that `webevidence` adds as `server.http-request` where the evidence
does not have all three. Their `query.` forms are checked as a signature only
when the configuration trusts forwarded evidence. Otherwise only
`query.signature` and `query.signature-input` are accepted, to say that a
signature was passed on.

A signature can cover the scheme of the request, on its own or as part of the
address. The element takes the scheme from the first of these that applies:

1. The `fixed_scheme` setting.
2. The `Forwarded`, `X-Origin-Proto`, and `X-Forwarded-Proto` headers, if
   `trust_forwarded_evidence` is on. If two of them disagree, or one can't be
   read, the scheme isn't known.
3. `server.request-scheme`, which `webevidence` sets to the scheme of the
   connection. With `ProxyFix`, that's the scheme from before the one nearest
   your application. If your server takes the scheme from a header itself, it's
   the scheme the server set.
4. `header.protocol`, if none of those three headers is there.

If the scheme isn't known, a signature that needs it is Unverified with reason
`ComponentUnavailable`.

If your gateway takes HTTPS and calls your site over HTTP, set `fixed_scheme`
to `https`. A signature an agent made for your `https` address then checks out.

Sometimes a request has no signature headers, but its query string or form has
a `signature` and a `signature-input` that says `web-bot-auth`. That's a
signature another server passed on. The element doesn't check it and reports
Unverified with reason `ForwardedNotTrusted`. The server that received the
headers is the place to check it. The reason is there to help you set up your
servers, so don't base a decision about the request on it.

The request line has to be exactly as it was sent, so the WSGI server must
give the request target as `RAW_URI` or `REQUEST_URI`. With a server that
gives neither, such as Python's own `wsgiref`, a signature that covers the
method, path, query, or target URI is Unverified with reason
`ComponentUnavailable`.

## The flow element

`AgentSignatureElement` is the flow element. It adds its properties under the
element data key `agent-signature`, and property names are matched without
regard to case.

| Property | Type | Description |
| --- | --- | --- |
| AgentSignature | string | The status, one of the five above. Always has a value. |
| AgentSignatureReason | string | The reason code. Always has a value. |
| AgentSignatureAgent | string | The `Signature-Agent` member value as the agent sent it. |
| AgentSignatureKeyId | string | The `keyid` parameter, the thumbprint of the agent's key. |
| AgentSignatureAlgorithm | string | The algorithm settled on. |
| AgentSignatureCreated | datetime | The time the `created` parameter names. |
| AgentSignatureExpires | datetime | The time the `expires` parameter names. |
| AgentSignatureNonce | string | The `nonce` parameter, when the agent sent one. |
| AgentSignaturePurpose | string | What the agent says it uses pages for. |
| AgentSignatureName | string | The `client_name` of the agent card. |
| AgentSignatureProductToken | string | The `rfc9309-product-token` of the agent card. |
| AgentSignatureCardUrl | string | The `client_id` of the agent card. |

A property with no value carries a message saying why.

The element gives only its own properties, and leaves Device Detection's as they
are, so it can go anywhere in the pipeline. `IsCrawler` is true for a request with
a Web Bot Auth signature if the data file has the pseudo header for it.

The settings are those of `AgentSignatureConfiguration`, given either as a
configuration or by name. The names are matched without regard to case or
underscores.

| Setting | Default | Description |
| --- | --- | --- |
| http_client | the default client | What fetches key directories. The default client follows no redirects, uses no proxy, whether the environment or the system names one, and connects only to an address that is globally reachable, checking every address a name resolves to. A client given here gets only the check of an address written in the URL, so it must check the addresses it resolves itself. It also has to end each fetch at the `timeout_seconds` it is given. The element cannot tell such a client's refusal of an address from another failure, so it logs a name that resolves to an address that may not be fetched as a warning, where the default client's is logged at debug level. |
| cache_size | 1000 | The most key directories held. Once it is full, addresses that have never given keys are dropped first, down to a tenth of it, then the least recently used of a site with more than an eighth of it, and else the least recently used of all. |
| cache_lifetime_seconds | 86400 | How long a fetched directory is used. Past that, the keys held answer while a fresh copy is fetched, for at most one further lifetime, so for two in all. |
| negative_cache_lifetime_seconds | 300 | How long a failed fetch is remembered. |
| wait_budget_seconds | 0.35 | How long a request waits in all for its fetches, the key directory, the agent card and those of every signature it carries, counted from its first wait, before it reads Timeout. The requests of one element share the time to wait: about three times this setting, given back at a tenth of the time that passes. Once it is used up, only the requests that would wait are affected. One that would wait for a key directory reads Timeout with no wait, and a later one finds the result of its fetch. One that would wait for an agent card from a registry goes on without it. |
| fetch_timeout_seconds | 5 | The time limit on one fetch, from when it starts to the last byte read. Time spent waiting for a free thread does not count. The default client tries each address of a host in turn, and gives each connection an equal share of the time left among the addresses still to try. It tries at most eight addresses, counting only those it may connect to. |
| clock_skew_seconds | 60 | The tolerance on `created` and `expires`. |
| max_lifetime_seconds | 0 | The longest a signature may be valid for, or 0 for no limit. |
| allow_legacy_signature_agent | True | Whether the bare quoted form of `Signature-Agent` is read. |
| allow_inline_directory | False | Whether a key set carried in a `data:` URI is used. |
| trust_forwarded_evidence | False | Whether the `query.` forms of the evidence are read, and whether the scheme in `Forwarded`, `X-Origin-Proto`, or `X-Forwarded-Proto` counts. Turn it on only in a service of your own that only your own servers can call. |
| fixed_scheme | None | The scheme of every request to your site, `http` or `https`. Any other value is refused when the element is built. |
| max_response_bytes | 262144 | The most bytes read from a directory, agent card, or registry. |
| concurrency | 64 | The most fetches run at once. A fetch that finds them all running waits for one to finish. While one waits, a fetch that has run for half a second can be ended to make room. It reads as Unverified with the reason DirectoryUnavailable, and is not remembered as a failure. The oldest fetch of the site with the most goes first where that site has more than an eighth of them, and else the oldest. A site is the end of a host name, such as `example.com`. The sites that wait take turns, and a fetch that waits can give way to one of a site with fewer waiting. A client given as `http_client` that cannot be stopped at once can have up to twice this many requests running for a while. The default client looks up at most four host names at once for each of these fetches. From half of that on, one site has at most an eighth, and a fetch past either limit reads as Unverified in the same way. It reads the certificates the system trusts once, so a change to them is seen after a restart. At most four fetches for each one run at once wait, and no more than `cache_size`. A fetch past that is not sent, reads as Unverified with the reason DirectoryUnavailable, and is not remembered as a failure. Each fetch holds a thread and a connection while it runs, so a small site can set a lower number. |
| registry | none | The address of a registry of agent cards, or a list of them. A registry is a text document that lists the address of one card on each line, and `#` starts a comment. An address that is not HTTPS, carries user information, or is not globally reachable is left out. See [Agent card registries](#agent-card-registries). |
| clock | the system clock | What gives the time in seconds since the epoch. |
| timer | a timer in real time | What a request waits by, what stops a fetch at its time limit, and what measures how long a directory or a failed fetch is kept. |

A period that is negative or longer than a year is refused when the element
is built. Every setting but the HTTP client, the clock and the timer can be
given in a pipeline configuration file.

```python
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_agentsignature import AgentSignatureElement

pipeline = (PipelineBuilder()
            .add(device_detection_engine)
            .add(AgentSignatureElement())
            .build())

flowdata = pipeline.create_flowdata()
flowdata.evidence.add_from_dict(evidence)
flowdata.process()
signature = flowdata.get("agent-signature")
print(signature.get("AgentSignature").value(),
      signature.get("AgentSignatureReason").value())
```

```json
{
  "PipelineOptions": {
    "Elements": [
      {
        "elementPath": "fiftyone_pipeline_agentsignature",
        "elementName": "AgentSignatureElement",
        "elementParameters": { "wait_budget_seconds": 0.5 }
      }
    ]
  }
}
```

`AgentSignatureEvaluator`, which the element wraps, works out the agent
signature of one request's evidence without a pipeline.

## Agent card registries

A card a registry lists gives the name, product token, and card address of an
agent whose keys are at the `jwks_uri` of the card, and the purpose where the
key directory gives none. It never changes the status of a signature.

A registry, and each card it lists, is kept for one hour from the end of its own
fetch. The next signature that names a key directory or a `jwks_uri` then starts
a new read on a thread of its own, and nothing is fetched while none arrives.
The registry and its cards are fetched one after another, and a card that is
listed more than once is fetched once. Each has a `fetch_timeout_seconds` of its
own, and one that answers after that is not used.

A card can be used as soon as it has been read. Until then the one from the read
before is used in its own hour. Where neither is there, a request waits for its
card only during the first `fetch_timeout_seconds` of the read, and never past
its `wait_budget_seconds`. Where a registry lists two cards for the same keys,
the first one is used. Each registry is read on its own, and where two have a
card for the same keys, the first registry you set counts, once it has its card.

The read goes on to the end of the list. An `http_client` of your own has to end
each fetch at the `timeout_seconds` it is given. Where a fetch is still running a
second after that, the rest of that registry is not read, and nothing more is
fetched for it until that fetch has ended. A registry or card that cannot be read
is tried again at the next read.

Closing the pipeline closes the element. A read that is running then ends before
its next fetch, and no other one starts. Call `close` on an
`AgentSignatureEvaluator` of your own once you are done with it.

## Logging

The element writes to the Python loggers under
`fiftyone_pipeline_agentsignature`.

| What happened | Level |
| --- | --- |
| A key directory, a JWKS, or an agent card was asked for and could not be read | A warning once an hour for each address and kind of document, for the first 1,000 in the hour, then debug |
| A registry is left out because its address may not be fetched | A warning when the element is built |
| A registry could not be read | A warning at each read |
| An agent card a registry lists could not be read | A warning for the first 1,000 in the hour, then debug |
| The read of a registry ended early | A warning with the reason |
| Some of the cards a registry lists could not be read | One warning at each read of the registry, with how many |
| Two cards in the registries name the same keys | Debug |
| A request was signed with a shared secret, which the protocol forbids | A warning once an hour for each key id, for the first 1,000 in the hour, then debug |
| An address was not asked for, because it may not be fetched, too many fetches wait, or no thread or timer could be started for the fetch | Debug |
| A key set carried in a `data:` URI could not be read | Debug |
| A request read Timeout | Debug |
| Stopping a fetch at its time limit raised an `Exception`, such as where your own HTTP client raises in its abort | Error, with where it was raised and its type |
| Something around a fetch raised an `Exception`, such as where your own `timer` raises | Error, with where it was raised and its type |

Each hour starts with the first warning in it. An address or a key id is cut
to 200 characters, with `...` after them. A quote mark or a character that
does not print is written as an escape, and a backslash as two.
`AgentSignatureEvaluator` writes the lines about requests
and fetches to the logger given as `logger`, where there is one, but for the
two at the error level, which always go to the package's own loggers.

In a pipeline, an address or a key id is first given to the `error_log_text`
method of each element, as the text of an error is, so a Cloud Request Engine
leaves out the License Key, the sealed result, and the transaction before the
text is cut. Where the address that failed is one an agent card names, the line
gives the card's address and says so. Where the media type is wrong, or the
fetch raised an exception, it says that and gives the exception's type.

An `Exception` that a logger or one of its handlers raises is dropped, so a
line that cannot be written changes no request's answer. Anything else it
raises on a request's own thread, such as `SystemExit`, reaches the caller.
Whatever is raised on the element's own threads, the fetches and the timer
carry on. The read of the registries carries on after an `Exception` from a
logger. Anything else a logger raises there, or anything your own `timer`
raises, ends that read, and the registry is read again after its hour. Where
stopping a fetch raises anything but an `Exception`, there is no error line.

Once the element is closed, the lines about the registries are written at the
debug level only. They give the address of a registry, and of a card it lists,
without its query and fragment.

## Example

The [agent signature example](https://github.com/51Degrees/51degrees-python/blob/main/pipeline/fiftyone_pipeline_agentsignature/examples/agent_signature.py)
needs no data file, no key and no network. It signs its own requests with a
key it creates and serves that key's directory from memory, and shows what
the element reports for a request with no
signature, one that checks out, one that does not, and one made for another
purpose. Run it from the `pipeline` folder, once the packages are installed,
with

```
python fiftyone_pipeline_agentsignature/examples/agent_signature.py
```

## Tests

Run the tests with `python -m tox` in this folder. They include the
answers of the .NET element for the same requests, held in
`tests/fixtures`. The tests that run the element after the on-premise
Device Detection engine are in that package's tests, in
`test_agent_signature.py`.

## Find out more

- [Build your own](https://51degrees.com/build-your-own?utm_source=pypi&utm_medium=package&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_agentsignature&utm_term=find-out-more-build-your-own)
- [Pipeline API documentation](https://51degrees.com/documentation/_pipeline_api__concepts__pipeline_basics.html?utm_source=pypi&utm_medium=package&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_agentsignature&utm_term=find-out-more-documentation)
- https://github.com/51Degrees/51degrees-python
