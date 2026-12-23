# Pipeline Agent Signature

![51Degrees](https://raw.githubusercontent.com/51Degrees/51degrees-python/main/.github/images/logo-160.png "Data rewards the curious") **Python Pipeline Agent Signature**

[Developer Documentation](https://51degrees.com/documentation/_pipeline_api__concepts__pipeline_basics.html?utm_source=pypi&utm_medium=package&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_agentsignature&utm_term=pipeline-agent-signature "Developer Documentation")

## Introduction

The Pipeline is a generic web request intelligence and data processing solution with the ability to add a range of 51Degrees and/or custom plug ins (Engines)

## Requirements

* Python 3.10+
* [cryptography](https://pypi.org/project/cryptography/) 41 or later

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
| Absent | The request carried neither a `Signature` nor a `Signature-Input` header. |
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
`server.request-query`. Their `query.` forms are read only when the
configuration trusts forwarded evidence.

```python
from fiftyone_pipeline_agentsignature import AgentSignatureEvaluator

evaluator = AgentSignatureEvaluator()
result = evaluator.evaluate({
    "header.host": "example.com",
    "header.protocol": "https",
    "header.signature": "...",
    "header.signature-input": "...",
    "header.signature-agent": "...",
})
print(result.status, result.reason)
```

## Find out more

- [Build your own](https://51degrees.com/build-your-own?utm_source=pypi&utm_medium=package&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_agentsignature&utm_term=find-out-more-build-your-own)
- [Pipeline API documentation](https://51degrees.com/documentation/_pipeline_api__concepts__pipeline_basics.html?utm_source=pypi&utm_medium=package&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_agentsignature&utm_term=find-out-more-documentation)
- https://github.com/51Degrees/51degrees-python
