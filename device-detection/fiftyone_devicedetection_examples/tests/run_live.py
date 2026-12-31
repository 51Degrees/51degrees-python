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

"""Runs an example in a process of its own with the time the live tests give
the cloud service, which live_cloud.py holds:

    python run_live.py <module, or path of a script> [arguments of the example]
"""

import os
import runpy
import sys

# This file's folder is the first that Python looks in when it is run.
import live_cloud

if __name__ == "__main__":
    example = sys.argv.pop(1)
    live_cloud.live_client().start()
    if os.path.isfile(example):
        runpy.run_path(example, run_name="__main__")
    else:
        runpy.run_module(example, run_name="__main__", alter_sys=True)
