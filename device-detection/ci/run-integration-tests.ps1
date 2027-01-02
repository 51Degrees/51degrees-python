param (
    [Parameter(Mandatory=$true)]
    [string]$RepoName,
    # False, from the root select-options.ps1, on every entry of a pull
    # request but one, so the browser contract runs once.
    [bool]$SeleniumContract = $true
)

if ($IsWindows) {
    # Shorten the temporary directory path to work around MSVC path lenght limit
    $env:TEMP = New-Item -ItemType Directory -Force -Path "C:\tmp"
    Write-Output $env:TEMP
}

$packages = "fiftyone_devicedetection_cloud", "fiftyone_devicedetection_examples"

# Without a resource key the tests that need one, which are marked live, are
# left out and every other test runs. A live test still fails when it finds
# no key, so a key that is passed but does not reach it is not missed.
# The selection is added to any options a caller set in PYTEST_ADDOPTS.
$addopts = $env:PYTEST_ADDOPTS
if (!$env:_51DEGREES_RESOURCE_KEY_BESPOKE) {
    Write-Output "::warning title=No resource key::_51DEGREES_RESOURCE_KEY_BESPOKE is not set, so the tests that need a resource key are skipped. They are marked live, and the other integration tests run. common-ci exports it from the organization secret of that name."
    $env:PYTEST_ADDOPTS = "$addopts -m `"not live`"".Trim()
}
# The cloud package runs without the CSV file too, because only its property
# coverage tests read the file, and they say so when it is missing.
if (!(Test-Path $RepoName/fiftyone_devicedetection_cloud/tests/51Degrees.csv)) {
    Write-Output "::warning file=$($MyInvocation.ScriptName),line=$($MyInvocation.ScriptLineNumber),title=No CSV File::CSV file wasn't found, so the cloud property coverage tests will not run."
}

# nightly-publish-main workflow doesn't create the examples package, so
# install-package.ps1 won't install it and its test dependencies won't get
# installed. That's why we install it here, as a special case.
if ($env:GITHUB_JOB -eq "Test") {
    Write-Output "Installing 'fiftyone_devicedetection_examples' package to install its dependencies"
    pip install $RepoName/fiftyone_devicedetection_examples || $(throw "pip install failed")
}

# The tests read the resource key from _51DEGREES_RESOURCE_KEY_BESPOKE, and
# give it to each example they run under the name the example reads.
# The data file update example's test reads the data license from
# _51DEGREES_LICENSE_KEY, which common-ci exports. It is left as it is.

try {
    ./python/run-integration-tests.ps1 -RepoName $RepoName -Packages $packages
} finally {
    $env:PYTEST_ADDOPTS = $addopts
}
$failures = @()
if ($LASTEXITCODE -ne 0) {
    $failures += "the Python integration tests exited with code $LASTEXITCODE"
}

if (-not $SeleniumContract) {
    Write-Output "Another entry runs the Selenium contract tests for this pull request."
    if ($failures.Count -gt 0) {
        throw "Integration tests failed: $($failures -join '; ')"
    }
    return
}

# The contract tests run against the cloud example when there is a resource
# key, and against the on-premise example when there is the TAC data file,
# which is only fetched when a licence is given.
$tac = "$PWD/assets/TAC-HashV41.hash"
$runCloud = [bool]$env:_51DEGREES_RESOURCE_KEY_BESPOKE
$runOnPremise = Test-Path $tac
if (-not $runCloud) {
    Write-Output "::warning file=$($MyInvocation.ScriptName),line=$($MyInvocation.ScriptLineNumber),title=No resource key::_51DEGREES_RESOURCE_KEY_BESPOKE is not set, so the Selenium contract tests will not run against the cloud example."
}
if (-not $runOnPremise) {
    Write-Output "::warning file=$($MyInvocation.ScriptName),line=$($MyInvocation.ScriptLineNumber),title=No TAC Data File::The TAC data file wasn't found, so the Selenium tests will not run against the on-premise example."
}
if (-not ($runCloud -or $runOnPremise)) {
    if ($failures.Count -gt 0) {
        throw "Integration tests failed: $($failures -join '; ')"
    }
    return
}

# The shared Selenium contract tests are run against the cloud example and the
# on-premise example in turn. Each result is also written as a trx file next
# to the other integration results, so it is published with them.
$resultsDir = (New-Item -ItemType Directory -Force -Path "$RepoName/test-results/integration").FullName

# Get the shared contract tests.
if (-not (Test-Path selenium-api-tests)) {
    git clone --depth 1 https://github.com/51Degrees/selenium-api-tests.git
    if ($LASTEXITCODE -ne 0) { throw "failed to clone selenium-api-tests" }
}

# The language of the examples, which the suite reads whichever example it
# drives.
$env:_51DEGREES_EXAMPLE_LANG = 'python'

# The examples run from their own virtual environment, created once here so a
# running example never holds a file the second setup would need to replace.
# .venv name is already taken by tox, so this venv uses another directory name.
# The packages the publish built, which common-ci's run-integration-tests.ps1
# above lists in this file when it runs in the publish Test job. Named from the
# checkout root, so it is resolved before the push below.
$builtPackages = "$PWD/package/pre-publish-requirements.txt"
$examplesDir = (Resolve-Path "$PSScriptRoot/../fiftyone_devicedetection_examples").Path
$py = Join-Path $examplesDir ($IsWindows ? ".virtualenv/Scripts/python.exe" : ".virtualenv/bin/python")
Push-Location $examplesDir
try {
    python3 -m venv .virtualenv
    if ($LASTEXITCODE -ne 0) { throw "failed to create the examples virtual environment" }
    if ($env:GITHUB_JOB -eq 'Test' -and (Test-Path $builtPackages)) {
        # The publish Test job runs the contract against the packages the publish
        # built, not the checkout, so it tests what will be published, as the
        # examples' pre-publish tox environment and the other languages' publish
        # tests do.
        & $py -m pip install -e . -r $builtPackages
    } else {
        # A pull request keeps the checkout: every 51Degrees package the examples
        # need comes from here rather than a package index, as in the examples'
        # tox.ini, so the examples run with the code they are released with.
        $deviceDetection = 'fiftyone_devicedetection', 'fiftyone_devicedetection_cloud',
            'fiftyone_devicedetection_onpremise', 'fiftyone_devicedetection_shared'
        $pipeline = 'fiftyone_pipeline_core', 'fiftyone_pipeline_engines',
            'fiftyone_pipeline_engines_fiftyone', 'fiftyone_pipeline_cloudrequestengine'
        $local = @($deviceDetection | ForEach-Object { '-e'; "../$_" }) +
            @($pipeline | ForEach-Object { '-e'; "../../pipeline/$_" })
        & $py -m pip install -e . @local
    }
    if ($LASTEXITCODE -ne 0) { throw "failed to install the examples package" }
    # run_live.py, which starts the cloud example, reads live_cloud.py, and
    # that has a fixture of pytest's.
    & $py -m pip install pytest
    if ($LASTEXITCODE -ne 0) { throw "failed to install pytest" }
} finally { Pop-Location }

# Starts one of this repository's web examples on the given port, waits for it
# to answer, runs the contract tests against it and stops it again. With
# -Live the example gives the cloud service the time the live tests give it,
# as a page without the cloud's values fails the contract. Returns a
# description of the failure, or nothing when every test passed.
function Test-Example([string]$Name, [string]$Module, [int]$Port, [switch]$Live) {
    Write-Host "Running Selenium tests against the $Name example on port $Port..."
    $example = $null
    try {
        Push-Location $examplesDir
        try {
            $env:_51DEGREES_EXAMPLE_HTTP_PORTS = $Port
            $start = $Live ? 'tests/run_live.py' : '-m'
            $example = & $py $start $Module 2>&1 &
        } finally { Pop-Location }

        # Wait for the example to come up, or to stop.
        $url = "http://localhost:$Port"
        $deadline = (Get-Date).AddSeconds(180)
        $ready = $false
        while (-not $ready -and (Get-Date) -lt $deadline -and $example.State -eq 'Running') {
            try {
                Invoke-WebRequest -Uri $url -TimeoutSec 10 -SkipHttpErrorCheck | Out-Null
                $ready = $true
            } catch {
                Start-Sleep -Seconds 2
            }
        }
        if (-not $ready) {
            return "the $Name example did not answer on $url (job state $($example.State))"
        }

        $env:_51DEGREES_EXAMPLE_URL = $url
        # Output goes to the host, so that only a failure is returned.
        dotnet test selenium-api-tests -c Release --filter TestCategory=Contract `
            --results-directory $resultsDir --logger "trx;LogFileName=selenium-$Name.trx" `
            --logger "console;verbosity=normal" | Out-Host
        if ($LASTEXITCODE -ne 0) {
            return "the Selenium contract tests against the $Name example exited with code $LASTEXITCODE"
        }
    } finally {
        if ($example) {
            Write-Host ">>> $Name example output >>>"
            Receive-Job $example | Out-Host
            Write-Host "<<< $Name example output <<<"
            Remove-Job -Force $example
        }
    }
}

# The cloud example, which reads its resource key from
# _51DEGREES_RESOURCE_KEY, the name a person running it sets. It is given the
# key for this run only. The example calls the cloud service that
# _51DEGREES_CLOUD_ENDPOINT names, or the public one when that is not set.
if ($runCloud) {
    $env:_51DEGREES_RESOURCE_KEY = $env:_51DEGREES_RESOURCE_KEY_BESPOKE
    try {
        $failures += Test-Example -Name 'cloud' `
            -Module 'fiftyone_devicedetection_examples.cloud.gettingstarted_web' -Port 8097 -Live
    } finally {
        Remove-Item Env:_51DEGREES_RESOURCE_KEY
    }
}

# The on-premise example. The contract tests need the device type and the
# JavaScript properties, which the Lite data file does not have, so it runs
# against the TAC data file.
if ($runOnPremise) {
    $env:_51DEGREES_DD_PATH = (Resolve-Path $tac).Path
    $failures += Test-Example -Name 'onpremise' `
        -Module 'fiftyone_devicedetection_examples.onpremise.gettingstarted_web' -Port 8098
    Remove-Item Env:_51DEGREES_DD_PATH
}

# A failure anywhere above must fail the job. This script is dot-sourced by
# common-ci, so an exit code is lost once a later step runs a command of its
# own, and only an error that stops the script is seen by the job.
$failures = @($failures | Where-Object { $_ })
if ($failures.Count -gt 0) {
    throw "Integration tests failed: $($failures -join '; ')"
}
