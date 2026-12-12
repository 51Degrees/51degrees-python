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
# fetch-assets.ps1 fetches it from common-ci's shared copy under its own name,
# along with the evidence, so either one missing is an error, not a reason to
# skip. The Enterprise file has RegisteredName, the property the console
# benchmark reads, so each lookup returns a value.
$dataFileName = '51Degrees-EnterpriseIpiV41.ipi'
$evidenceFileName = 'ip-intelligence-evidence.yml'
# The tier the loaded data set must report, being the Enterprise data file.
$allowedTier = 'IPIV4Enterprise'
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
# from the product's folder, so the path is resolved first.
$assets = (Resolve-Path assets).Path

Push-Location $RepoName
try {
    Write-Output "Running Web performance tests on $dataFileName"
    python fiftyone_ipintelligence_examples/performance-tests/test_performance.py "$assets/$dataFileName" "$assets/$evidenceFileName" --output || $(throw "benchmark failed with code: $LASTEXITCODE")

    # The benchmark reads the tier from the data set it loaded and fails,
    # measuring nothing, unless it is this one, whatever the file is called.
    # Only its figures are published.
    Write-Output "Running Console performance tests on $dataFileName with $threads threads"
    python fiftyone_ipintelligence_examples/src/fiftyone_ipintelligence_examples/onpremise/performance_console.py --data_file "$assets/$dataFileName" --evidence_file "$assets/$evidenceFileName" --allowed_tiers $allowedTier --threads $threads --json_output $pwd/summary.json || $(throw "performance tests failed with $LASTEXITCODE")

    # The root step puts every product's figures in the one summary of the
    # configuration, beside Device Detection's detections, so these are
    # written as lookups. Those are the names most languages graph IP
    # Intelligence under, so the graph is
    # perf-graph-<Name>-LookupsPerSecond-latest.png as theirs is.
    $Results = Get-Content $pwd/summary.json | ConvertFrom-Json
    @{
        HigherIsBetter = @{
            LookupsPerSecond = $Results.DetectionsPerSecond
        };
        LowerIsBetter = @{
            AvgMillisecsPerLookup = $Results.MsPerDetection
        }
    } | ConvertTo-Json | Out-File $perfSummary/results_$Name.json
} finally {
    Pop-Location
}
