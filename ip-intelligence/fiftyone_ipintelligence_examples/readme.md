# 51Degrees IP Intelligence Engines - Examples

![51Degrees](https://raw.githubusercontent.com/51Degrees/51degrees-python/main/.github/images/logo-160.png "Data rewards the curious") **Python IP Intelligence**

[Developer Documentation](https://51degrees.com/documentation/_ip_intelligence__quickstart.html?utm_source=github&utm_medium=readme&utm_campaign=51degrees-python&utm_content=fiftyone_ipintelligence_examples-readme.md&utm_term=51degrees-ip-intelligence-engines-examples "developer documentation")

## Introduction

Usage examples for the 51Degrees IP intelligence engines.

An alternative to MaxMind, IP2Location, IPinfo, DB-IP and Digital Element.

## Cloud examples

Require a resource key in the `_51DEGREES_RESOURCE_KEY` environment variable.
Obtain one from the [51Degrees configuration page](https://51degrees.com/configure/?utm_source=github&utm_medium=readme&utm_campaign=51degrees-python&utm_content=fiftyone_ipintelligence_examples-readme.md&utm_term=cloud-examples).

- `cloud/gettingstarted_console.py` - resolve IP addresses using the
  cloud service from the console.
- `cloud/getallproperties_console.py` - resolve an IP address and list
  every property returned by the cloud service.
- `cloud/metadata_console.py` - list the properties and accepted evidence
  keys exposed by the cloud service.
- `cloud/mixed_console.py` - combine device detection and IP intelligence
  in a single cloud pipeline (requires the device detection package).
- `cloud/countries_console.py` - list the countries an IP address is
  most likely in, with their names translated to the browser's
  language, as a country dropdown needs (requires a key carrying the
  translated country names).
- `cloud/gettingstarted_web/` - Flask web app using the cloud service.

```
python -m fiftyone_ipintelligence_examples.cloud.gettingstarted_console
python -m fiftyone_ipintelligence_examples.cloud.getallproperties_console
python -m fiftyone_ipintelligence_examples.cloud.metadata_console
python -m fiftyone_ipintelligence_examples.cloud.mixed_console
python -m fiftyone_ipintelligence_examples.cloud.countries_console
python -m fiftyone_ipintelligence_examples.cloud.gettingstarted_web
```

## On-premise examples

Use a `.ipi` data file in the format the engine reads (see
[Data files](../readme.md#data-files)). The data repository, at
`cxx/data`, links to the two free data files, and an example downloads the
one it uses the first time it is missing, so the examples run from a fresh
clone with no settings. The free Lite data file (`51Degrees-LiteV41.ipi`)
has the registration properties, such as RegisteredName and
RegisteredCountry, and most examples use it. The free ASN data file
(`51Degrees-IPIV4AsnIpiV41.ipi`) has the ASN properties and is far smaller,
so the performance and data file update examples use it.

The location, range and connection properties are only in the Enterprise
data file. An example run on a free data file shows each property it lacks
as needing the Enterprise data file, and gives a link to
[contact us](https://51degrees.com/contact-us?utm_source=github&utm_medium=readme&utm_campaign=51degrees-python&utm_content=fiftyone_ipintelligence_examples-readme.md&utm_term=on-premise-examples) about a copy.
The countries and comparison examples need those properties throughout, so
on a free data file they say which they need and stop. Supply the path to
an Enterprise data file as the first command line argument, or with `-d`,
to see every property.

- `onpremise/gettingstarted_console.py` - resolve IP addresses from the
  console using a local data file.
- `onpremise/metadata_console.py` - show the data file's tier and
  publish date, the properties it has with the component of each, and the
  accepted evidence keys.
- `onpremise/countries_console.py` - list the countries an IP address is
  most likely in, with their names translated (needs the Enterprise data
  file).
- `onpremise/offlineprocessing.py` - batch process the evidence file
  from the data repository.
- `onpremise/performance_console.py` - benchmark the number of IP lookups
  performed per second, with the same work as the .NET performance example.
  The Java example differs in two ways, as each of its threads looks up the
  same first 10,000 records, where here every record is looked up once,
  shared among the threads, and it names only the property it reads. The
  pipeline holds the engine alone, with the MaxPerformance
  profile and only RegisteredName and AsnName named. Up to 20,000 records of
  the evidence file are shared among 4 threads by default (`-t` sets
  another number), after one untimed pass over them, and RegisteredName is
  read from each result, or AsnName with the free ASN data file. Lookups a
  second are the threads times the lookups divided by the sum of the
  seconds each thread took, as .NET and Java compute them, and the rate over
  the wall clock time is printed beside it.
- `onpremise/compare_console.py` - compare the location returned for each
  IP address against a CSV of known-true locations.
- `onpremise/datafileupdate_console.py` - demonstrate automatic data file
  updates (needs a licence key, and without one says where to ask for one).
- `onpremise/mixed_console.py` - combine device detection and IP
  intelligence in a single on-premise pipeline (requires the device
  detection package and a `.hash` data file).
- `onpremise/gettingstarted_web/` - Flask web app using the on-premise
  engine.

```
python -m fiftyone_ipintelligence_examples.onpremise.gettingstarted_console [data-file]
python -m fiftyone_ipintelligence_examples.onpremise.metadata_console [data-file]
python -m fiftyone_ipintelligence_examples.onpremise.countries_console [data-file]
python -m fiftyone_ipintelligence_examples.onpremise.offlineprocessing [data-file [evidence-file]]
python -m fiftyone_ipintelligence_examples.onpremise.performance_console [-d data-file] [-e evidence-file] [-t threads]
python -m fiftyone_ipintelligence_examples.onpremise.compare_console [-d data-file] [-t truth-file]
python -m fiftyone_ipintelligence_examples.onpremise.datafileupdate_console [license-key [data-file [product]]]
python -m fiftyone_ipintelligence_examples.onpremise.mixed_console [hash-file [ipi-file]]
python -m fiftyone_ipintelligence_examples.onpremise.gettingstarted_web
```

The mixed examples combine device detection with IP intelligence and so
require the device detection package, installed via the `mixed` extra:

```
pip install -e fiftyone_ipintelligence_examples[mixed]
```

The only .NET example not ported is `Metrics-Console`, as the on-premise
engine's range enumeration API is not exposed through the Python wrapper.

## Web examples

The `cloud/gettingstarted_web/` and `onpremise/gettingstarted_web/` examples
are Flask web applications. A Flow Data cannot be used by two threads at
once, so each of them creates a Flow Data for each request, uses it only in
the code that handles that request, and closes it when the request ends. To
hand work to another thread or task, read the values it needs from the Flow
Data first and pass those values, not the Flow Data.

### Behind a proxy

The web examples look up the address of the connection. Behind a reverse
proxy or a load balancer that is the proxy's address, so the page shows the
proxy's country. The proxy puts the visitor's address in the
`X-Forwarded-For` header, but a visitor can send that header too, so the
examples don't read it. An application behind a proxy tells Flask how many
proxies of its own to trust, and `request.remote_addr` is then the visitor's
address. With one proxy, that is:

```python
from werkzeug.middleware.proxy_fix import ProxyFix

app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1)
```

Set `x_for` to the exact number of proxies that add to the header. With none
in front of the application, leave `ProxyFix` out, because anyone could then
choose the address that is looked up.
