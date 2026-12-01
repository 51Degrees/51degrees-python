param (
    [Parameter(Mandatory)][string]$RepoName,
    # The branch a pull request merges into, which its changes are measured
    # against.
    [string]$Branch = 'main',
    # False, from select-options.ps1, on every entry of a pull request but
    # one, so the browser contract runs once.
    [bool]$SeleniumContract = $true
)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot 'dispatch.ps1')

# The cloud tests call the staging cloud when CI names it, because the
# production cloud does not yet offer every property today's data files hold.
# They keep _51DEGREES_RESOURCE_KEY_BESPOKE, which the staging cloud knows and
# which carries every product they ask for. Remove this once the production
# cloud has the release. The endpoint is put back afterwards, as common-ci
# runs the later steps in the same process.
$savedEndpoint = $env:_51DEGREES_CLOUD_ENDPOINT
if ($env:CLOUD_STAGING_ENDPOINT) {
    Write-Output ("The cloud tests call the staging cloud " +
        "CLOUD_STAGING_ENDPOINT names.")
    $env:_51DEGREES_CLOUD_ENDPOINT = $env:CLOUD_STAGING_ENDPOINT
} else {
    Write-Output ("CLOUD_STAGING_ENDPOINT is not set, so the cloud tests " +
        "call the cloud _51DEGREES_CLOUD_ENDPOINT names.")
}

try {
    Invoke-ProductStep 'run-integration-tests' $RepoName $PSBoundParameters
} finally {
    $env:_51DEGREES_CLOUD_ENDPOINT = $savedEndpoint
}
