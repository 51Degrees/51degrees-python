param (
    [Parameter(Mandatory=$true)]
    [string]$RepoName,
    [Parameter(Mandatory=$true)]
    [string]$Name,
    [boolean]$RunPerformance = $True
)
$ErrorActionPreference = 'Stop'

if (!$RunPerformance) {
    Write-Output "Skipping performance tests"
    return
}

# The published figures are only ever for a paid data file, so both
# benchmarks measure on the TAC data file and no other file is measured in
# its place. fetch-assets.ps1 puts it in the assets with the evidence, so
# either one missing is an error. The Distributor gives the file for the data
# license key, and in GitHub Actions it comes from the copy that common-ci's
# Nightly Shared Assets workflow downloads each day.
$dataFileName = 'TAC-HashV41.hash'
$evidenceFileName = '20000 Evidence Records.yml'
# The tiers the loaded data set may report, being the paid Device Detection
# data files.
$allowedTiers = 'TAC,Enterprise'
# The threads the console benchmark shares the records among, the number the
# .NET and Java performance benchmarks use. It is the benchmark's default
# too, and is passed so that the log shows it.
$threads = 4
foreach ($file in $dataFileName, $evidenceFileName) {
    if (!(Test-Path "assets/$file")) {
        throw "$file is not in the assets, so the performance tests cannot run"
    }
}

$perfSummary = New-Item -ItemType directory -Path $RepoName/test-results/performance-summary -Force

# The assets are in the common-ci folder this runs from. The tests below run
# from the product's folder, so the path is resolved first: '../assets' from
# there only worked while the product was a repository of its own.
$assets = (Resolve-Path assets).Path

Push-Location $RepoName
try {
    Write-Output "Running Web performance tests on $dataFileName"
    python fiftyone_devicedetection_examples/performance-tests/test_performance.py "$assets/$dataFileName" "$assets/$evidenceFileName" --output || $(throw "benchmark failed with code: $LASTEXITCODE")

    # The benchmark reads the tier from the data set it loaded and fails,
    # measuring nothing, unless it is one of these, whatever the file is
    # called. Only its figures are published.
    Write-Output "Running Console performance tests on $dataFileName with $threads threads"
    python fiftyone_devicedetection_examples/src/fiftyone_devicedetection_examples/onpremise/performance.py --data_file "$assets/$dataFileName" --evidence_file "$assets/$evidenceFileName" --allowed_tiers $allowedTiers --threads $threads --json_output $pwd/summary.json || $(throw "performance tests failed with $LASTEXITCODE")

    $Results = Get-Content $pwd/summary.json | ConvertFrom-Json
    @{
        HigherIsBetter = @{
            DetectionsPerSecond = $Results.DetectionsPerSecond
        };
        LowerIsBetter = @{
            AvgMillisecsPerDetection = $Results.MsPerDetection
        }
    } | ConvertTo-Json | Out-File $perfSummary/results_$Name.json
} finally {
    Pop-Location
}
