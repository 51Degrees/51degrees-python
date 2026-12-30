# Checks that pytest leaves out the tests given, all of them and no other, and
# fails if not. pytest leaves out every test whose name begins with the text
# it is given, and says nothing of a name it doesn't find.
param (
    # The names ci/get-left-out-examples.ps1 gave.
    [Parameter(Mandatory)][AllowEmptyCollection()][string[]]$Tests,
    # The folder of the examples package.
    [Parameter(Mandatory)][string]$Path,
    # Lists the tests pytest collects, one name on a line, with the arguments
    # given.
    [scriptblock]$Collect = {
        param($Arguments)
        python -m pytest -p no:cacheprovider --collect-only -q `
            --continue-on-collection-errors @Arguments
    }
)
$ErrorActionPreference = 'Stop'

if ($Tests.Count -eq 0) { return }

function Get-Tests([string[]]$Listing) {
    # A test with parameters is listed once for each, with them in brackets.
    $Listing | Where-Object { $_ -match '^\S+\.py::' } |
        ForEach-Object { $_ -replace '\[.*$', '' } | Sort-Object -Unique
}

Push-Location $Path
try {
    $listing = @(& $Collect @())
    $all = @(Get-Tests $listing)
    $kept = @(Get-Tests (& $Collect @($Tests | ForEach-Object { "--deselect=$_" })))
} finally {
    Pop-Location
}
$gone = @($all | Where-Object { $kept -cnotcontains $_ })
$wrong = @($Tests | Where-Object { $gone -cnotcontains $_ } |
    ForEach-Object {
        "$_ is listed, and pytest has no test of that name to leave out. " +
            'Give the whole name of a test, without brackets.'
    })
$wrong += @($gone | Where-Object { $Tests -cnotcontains $_ } |
    ForEach-Object { "$_ is not listed, and pytest would leave it out." })
if ($wrong) {
    # A file that can't be imported has no tests, and pytest says why.
    $listing | Out-Host
    throw "ci/unreleased-examples.json is wrong for ${Path}: $($wrong -join ' ')"
}
