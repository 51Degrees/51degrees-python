# The checks that .github/workflows/check-pull-request.yml runs on every pull
# request, whichever files it changes.
#
# Nothing may turn a compiler warning off for the C++ wrappers.

# This sets no error preference, because the tests would inherit it.
$tests = New-PesterConfiguration
$tests.Run.Path = "$PSScriptRoot/native-warnings.Tests.ps1"
$tests.Run.Exit = $true
Invoke-Pester -Configuration $tests
