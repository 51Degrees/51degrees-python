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

function Get-Collected([string[]]$Arguments) {
    # A test with parameters is listed once for each, with them in brackets.
    & $Collect $Arguments | Where-Object { $_ -match '^\S+\.py::' } |
        ForEach-Object { $_ -replace '\[.*$', '' } | Sort-Object -Unique
}

Push-Location $Path
try {
    $all = @(Get-Collected @())
    $kept = @(Get-Collected ($Tests | ForEach-Object { "--deselect=$_" }))
} finally {
    Pop-Location
}
$gone = @($all | Where-Object { $kept -cnotcontains $_ })
$wrong = @($Tests | Where-Object { $gone -cnotcontains $_ } |
    ForEach-Object { "$_ is listed, and pytest would run it." })
$wrong += @($gone | Where-Object { $Tests -cnotcontains $_ } |
    ForEach-Object { "$_ is not listed, and pytest would leave it out." })
if ($wrong) {
    throw "ci/unreleased-examples.json is wrong for ${Path}: $($wrong -join ' ')"
}
