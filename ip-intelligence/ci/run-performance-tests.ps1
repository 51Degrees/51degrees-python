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

# The benchmarks measure on the Enterprise data file, the one customers run.
# fetch-assets.ps1 puts it in the assets under its own name, along with the
# evidence, so either one missing is an error, not a reason to skip. The
# Distributor gives the file for the data license key, and in GitHub Actions
# it comes from the copy that common-ci's Nightly Shared Assets workflow
# downloads each day. The Enterprise file has RegisteredCountry, the property the benchmarks
# read, so each lookup returns a value.
$dataFileName = '51Degrees-EnterpriseIpiV41.ipi'
$evidenceFileName = 'ip-intelligence-evidence.yml'
# The records in the evidence file, all of which the console benchmark times.
$recordLimit = 20000
foreach ($file in $dataFileName, $evidenceFileName) {
    if (!(Test-Path "assets/$file")) {
        throw "$file is not in the assets, so the performance tests cannot run"
    }
}

$perfSummary = New-Item -ItemType directory -Path $RepoName/test-results/performance-summary -Force

# The assets are in the common-ci folder this runs from. The tests below run
# from the product's folder, so the path is resolved first.
$assets = (Resolve-Path assets).Path

Push-Location $RepoName
try {
    Write-Output "Running Web performance tests on $dataFileName"
    python fiftyone_ipintelligence_examples/performance-tests/test_performance.py "$assets/$dataFileName" "$assets/$evidenceFileName" --output || $(throw "benchmark failed with code: $LASTEXITCODE")

    Write-Output "Running Console performance tests on $dataFileName"
    # The benchmark reads the tier from the data set it loaded and fails,
    # measuring nothing, when that is a free data file, whatever the file is
    # called. Only its figures are published.
    # Every record of the evidence file is timed, as the Device Detection
    # benchmark times every User-Agent and the C benchmark every address.
    python fiftyone_ipintelligence_examples/src/fiftyone_ipintelligence_examples/onpremise/performance_console.py --data_file "$assets/$dataFileName" --evidence_file "$assets/$evidenceFileName" --record_limit $recordLimit --paid_data_file_only --json_output $pwd/summary.json || $(throw "performance tests failed with $LASTEXITCODE")

    # The root step puts every product's figures in the one summary of the
    # configuration, and Device Detection measures the same things, so these
    # carry the product's name.
    $Results = Get-Content $pwd/summary.json | ConvertFrom-Json
    @{
        HigherIsBetter = @{
            IpIntelligence_DetectionsPerSecond = $Results.DetectionsPerSecond
        };
        LowerIsBetter = @{
            IpIntelligence_AvgMillisecsPerDetection = $Results.MsPerDetection
        }
    } | ConvertTo-Json | Out-File $perfSummary/results_$Name.json
} finally {
    Pop-Location
}
