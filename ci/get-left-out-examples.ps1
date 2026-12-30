# Writes the examples' tests to leave out of a run against the published
# packages, one pytest name on a line, for the examples package in Path.
#
# ci/unreleased-examples.json lists each test that needs a change to a package
# that isn't released yet. Such a test is left out while the published version
# of that package is Until or older, and the log and the run's summary say so.
# With any later version it runs again, without a change here. Remove the entry
# once a later version is published.
param (
    # The file ci/get-published-versions.ps1 wrote.
    [Parameter(Mandatory)][string]$Published,
    # The folder of the examples package, from the root of the repository.
    [Parameter(Mandatory)][string]$Path,
    [string]$List = (Join-Path $PSScriptRoot 'unreleased-examples.json')
)
$ErrorActionPreference = 'Stop'

$versions = @{}
foreach ($line in Get-Content $Published) {
    $name, $version = $line -split '==', 2
    $versions[$name] = [version]$version
}

$root = Split-Path $PSScriptRoot
foreach ($entry in Get-Content -Raw $List | ConvertFrom-Json) {
    if ($entry.Path -ne $Path) { continue }
    # A test that was renamed would run again unseen, so it is an error.
    # So is one that names the wrong class or leaves it out, as pytest would
    # still run it. Only a test outside a class starts its line.
    $file, [string[]]$names = $entry.Test -split '::'
    $source = Join-Path $root $Path $file
    $patterns = @($names | Select-Object -SkipLast 1 |
        ForEach-Object { "^\s*class $_\b" })
    $patterns += ($patterns ? '^\s+' : '^') + "(async )?def $($names[-1])\("
    foreach ($pattern in $patterns) {
        if (-not (Test-Path $source) -or
            -not (Select-String -Quiet -CaseSensitive -Path $source -Pattern $pattern)) {
            throw "$($entry.Test) is in ci/unreleased-examples.json and not in $Path."
        }
    }
    $version = $versions[$entry.Package -replace '_', '-']
    if ($null -eq $version) {
        throw "$($entry.Package) is not one of the published packages."
    }
    if ($version -gt [version]$entry.Until) { continue }
    $said = "$($entry.Test) is left out, as $($entry.Package) $version " +
        "does not have $($entry.Needs)."
    Write-Host $said
    if ($env:GITHUB_STEP_SUMMARY) {
        "- $said" | Add-Content $env:GITHUB_STEP_SUMMARY
    }
    $entry.Test
}
