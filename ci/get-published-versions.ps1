# Writes the version of each published package that the examples are tested
# against, one 'name==version' on a line, for pip.
#
# Each package is pinned, so pip installs that version or fails, and never an
# older one that happens to satisfy the others.
#
# After a publish, each package it released has the tag '<package>/<version>'
# on the commit it published, which ci/publish-package.ps1 pushes once the
# package is uploaded. PyPI can take a while to list a new version, so such a
# package is pinned to the version its tag names, waiting until PyPI lists it,
# rather than to whatever PyPI gives as the latest at that moment. Any other
# package is pinned to its latest version on PyPI.
#
# A package that PyPI doesn't have and that has no release tag has never been
# released, so it is left out, and the log says so. One with a release tag
# should be on PyPI, so it still fails.
param (
    # The version of every package, or empty for the latest of each.
    [string]$Version,
    # The commit a publish released, or empty.
    [string]$PublishedCommit,
    [Parameter(Mandatory)][string]$Destination,
    # The longest to wait for PyPI to list a version a publish tagged, and how
    # long to wait between asking, in seconds.
    [int]$WaitSeconds = 900,
    [int]$RetrySeconds = 15
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true

$version = "$Version".Trim()
if ($version -and $version -notmatch '^\d+\.\d+\.\d+$') {
    Write-Host "::error::'$version' is not a version such as 4.6.2."
    exit 1
}

# The packages with a release tag, and the version of each package the publish
# released, read from the tags on the published commit. Both are by the name
# PyPI gives a package.
$released = @{}
$tagged = @{}
$commit = "$PublishedCommit".Trim()
foreach ($line in (git ls-remote --tags origin)) {
    $sha, $ref = $line -split "`t", 2
    $tag = $ref -replace '^refs/tags/' -replace '\^\{\}$'
    if ($tag -match '^(?<name>\w+)/(?<version>\d+\.\d+\.\d+)$') {
        $name = $Matches.name -replace '_', '-'
        $released[$name] = $true
        if (-not $version -and $commit -and $sha -eq $commit) {
            $tagged[$name] = $Matches.version
        }
    }
}

# Whether PyPI's simple index, which pip reads, lists a version.
function Test-OnPyPI([string]$Name, [string]$Version) {
    try {
        $index = Invoke-RestMethod "https://pypi.org/simple/$Name/" `
            -Headers @{ Accept = 'application/vnd.pypi.simple.v1+json' }
        return @($index.versions) -contains $Version
    } catch {
        return $false
    }
}

# A package's latest version on PyPI, or nothing where PyPI doesn't have the
# package. A connection can drop, and -MaximumRetryCount doesn't count that,
# so it's asked again here.
function Get-LatestOnPyPI([string]$Name) {
    for ($try = 1; ; $try++) {
        try {
            return (Invoke-RestMethod "https://pypi.org/pypi/$Name/json").info.version
        } catch {
            if ($_.Exception.Response.StatusCode -eq 404) { return $null }
            if ($try -eq 5) { throw }
            Start-Sleep -Seconds $RetrySeconds
        }
    }
}

$names = Get-Content -Raw (Join-Path $PSScriptRoot 'packages.json') |
    ConvertFrom-Json | Where-Object Publish |
    ForEach-Object { $_.Name -replace '_', '-' }
$pins = foreach ($name in $names) {
    $pinned = $version
    if (-not $released.ContainsKey($name) -and -not (Get-LatestOnPyPI $name)) {
        Write-Host "$name has never been released, so it is left out."
        continue
    }
    if (-not $pinned -and $tagged.ContainsKey($name)) {
        $pinned = $tagged[$name]
        $deadline = (Get-Date).AddSeconds($WaitSeconds)
        while (-not (Test-OnPyPI $name $pinned)) {
            if ((Get-Date) -ge $deadline) {
                Write-Host ("::error title=Not on PyPI::The publish tagged " +
                    "$name $pinned, which PyPI did not list within " +
                    "$WaitSeconds seconds.")
                exit 1
            }
            Start-Sleep -Seconds $RetrySeconds
        }
    }
    if (-not $pinned) {
        $pinned = Get-LatestOnPyPI $name
        if (-not $pinned) {
            Write-Host ("::error title=Not on PyPI::$name has a release tag, " +
                "and PyPI does not have it.")
            exit 1
        }
    }
    "$name==$pinned"
}
if (-not $pins) {
    Write-Host '::error::None of the packages has been released.'
    exit 1
}
$pins | Set-Content $Destination
if ($env:GITHUB_STEP_SUMMARY) {
    @('| Package | Version |', '| --- | --- |') +
        ($pins | ForEach-Object { "| $($_ -replace '==', ' | ') |" }) |
        Add-Content $env:GITHUB_STEP_SUMMARY
}
$pins
