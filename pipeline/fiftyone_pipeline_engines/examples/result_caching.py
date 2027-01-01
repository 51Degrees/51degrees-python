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

## @example result_caching.py
#
# This example adds a cache to an engine. The engine finds out whether a
# number is prime, which is slow for a large number. With a cache, a result
# is worked out once for the same evidence, and the cache answers after that.
#
# You will learn:
#
# 1. How to add a cache to an engine
# 2. That evidence seen before is answered from the cache, without the engine
#    doing its work again
# 3. What makes two requests the same to the cache
#
# A cache suits an engine whose result depends only on its evidence and takes
# longer to work out than to look up. The results in it are shared between
# requests, so they must not be changed. The 51Degrees on-premise engines
# don't take a cache, because their results are read from native memory,
# which isn't safe to share between requests.
#
# This example is available in full on [GitHub](https://github.com/51Degrees/51degrees-python/blob/main/pipeline/fiftyone_pipeline_engines/examples/result_caching.py).
#
# It needs no key, no data file and no network. Run it from the pipeline
# folder, once fiftyone_pipeline_core and fiftyone_pipeline_engines are
# installed, with
# ```
# python fiftyone_pipeline_engines/examples/result_caching.py
# ```
#
# Expected output, before the Find out more section:
# ```
# Without a cache:
# 2147483647 is prime. Numbers checked so far: 1
# 2147483647 is prime. Numbers checked so far: 2
# 2147483649 is not prime. Numbers checked so far: 3
#
# With a cache:
# 2147483647 is prime. Numbers checked so far: 1
# 2147483647 is prime. Numbers checked so far: 1
# 2147483649 is not prime. Numbers checked so far: 2
# ```

from fiftyone_pipeline_core.basiclist_evidence_keyfilter import \
    BasicListEvidenceKeyFilter
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_engines.aspectdata_dictionary import \
    AspectDataDictionary
from fiftyone_pipeline_engines.engine import Engine
from fiftyone_pipeline_engines.lru_cache import LRUEngineCache

# Where to go next, printed when the example ends.
FIND_OUT_MORE = [
    ("Result caching",
     "https://51degrees.com/documentation/_pipeline_api__features__result_caching.html?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_engines-examples-result_caching.py&utm_term=find-out-more-result-caching"),
    ("Pipeline API documentation",
     "https://51degrees.com/documentation/_pipeline_api__concepts__pipeline_basics.html?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_engines-examples-result_caching.py&utm_term=find-out-more-documentation"),
    ("Contact us",
     "https://51degrees.com/contact-us?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_engines-examples-result_caching.py&utm_term=find-out-more-contact"),
    ("Pipeline API for Python",
     "https://github.com/51Degrees/51degrees-python/tree/main/pipeline"),
    ("Pipeline API specification",
     "https://github.com/51Degrees/specifications/tree/main/pipeline-specification"),
]

# The evidence the engine reads.
NUMBER = "query.number"

# The numbers the example checks, the first of them twice.
NUMBERS = [2147483647, 2147483647, 2147483649]

# The most results the cache holds. When it is full, the one used longest ago
# makes way for a new one.
CACHE_SIZE = 100


class PrimeCheckerEngine(Engine):

    """!
    An engine that takes a number as evidence and says whether it is prime.
    It counts the numbers it checks, so the example can show when the cache
    answers in its place.
    """

    def __init__(self):

        super(PrimeCheckerEngine, self).__init__()

        # The results are kept in the flow data under this key, so they are
        # read as flowdata.primechecker.
        self.datakey = "primechecker"

        self.properties = {
            "isprime": {
                "type": "bool",
                "description": "Whether the number is prime."
            }
        }

        self.checked = 0

    def get_evidence_key_filter(self):

        """!
        The evidence the engine reads. The cache tells requests apart by
        this evidence alone, so two requests that differ only in evidence
        the engine doesn't read share a result.
        """

        return BasicListEvidenceKeyFilter([NUMBER])

    def process_internal(self, flowdata):

        """!
        The work of the engine. With a cache, this only runs for evidence
        that has no result in the cache.
        """

        self.checked += 1

        number = flowdata.evidence.get(NUMBER)
        flowdata.set_element_data(
            AspectDataDictionary(self, {"isprime": self.is_prime(number)}))

    @staticmethod
    def is_prime(number):

        """!
        Whether a number is prime, found by trying to divide it by each odd
        number up to its square root.
        """

        if number < 2:
            return False
        if number % 2 == 0:
            return number == 2
        divisor = 3
        while divisor * divisor <= number:
            if number % divisor == 0:
                return False
            divisor += 2
        return True


def check_numbers(engine):

    """!
    Check each number with a pipeline made of the engine alone.
    """

    # A console has no page, so leave out the elements that write the
    # client-side script and set response headers.
    settings = {
        "add_javascript_builder": False,
        "use_setheader_properties": False,
    }

    # The pipeline is closed at the end of the with block, and each flow
    # data once its result has been read.
    with PipelineBuilder(settings).add(engine).build() as pipeline:
        for number in NUMBERS:
            with pipeline.create_flowdata() as flowdata:
                flowdata.evidence.add(NUMBER, number)
                flowdata.process()
                answer = "is" if flowdata.primechecker.isprime else "is not"
            print(f"{number} {answer} prime. "
                  f"Numbers checked so far: {engine.checked}")


def print_find_out_more():

    """!
    Print the "Find out more" section, a line of "=" and then each label
    with its link.
    """

    print("=" * 79)
    print("Find out more:")
    for label, url in FIND_OUT_MORE:
        print(f"\t{label}: {url}")


def main():

    print("Without a cache:")
    check_numbers(PrimeCheckerEngine())

    print()
    print("With a cache:")
    engine = PrimeCheckerEngine()
    # This is all it takes. Any class with the get_cache_value and
    # set_cache_value methods of DataKeyedCache can be given here, such as
    # one that keeps its results outside the process.
    engine.set_cache(LRUEngineCache(CACHE_SIZE))
    check_numbers(engine)

    print_find_out_more()


if __name__ == "__main__":
    main()
