# Tests that the step scripts which call pip without dispatch.ps1 have it try
# again ten times. Each runs a copy of the script in a folder of its own, where the
# common-ci script it calls is a stand-in that writes down what pip would read.

BeforeAll {
    $script:Before = $env:PIP_RETRIES

    # Runs $Script from this folder in a new process, with PIP_RETRIES as
    # $Value, and gives what the common-ci script $Calls sees.
    function Get-RetriesSeen([string]$Script, [string]$Calls, [string]$Value,
            [string[]]$Arguments) {
        $root = New-Item -ItemType Directory (Join-Path $TestDrive ([Guid]::NewGuid()))
        $null = New-Item -ItemType Directory (Join-Path $root 'python'), (Join-Path $root 'ci')
        Copy-Item (Join-Path $PSScriptRoot $Script),
            (Join-Path $PSScriptRoot 'pip-retries.ps1') (Join-Path $root 'ci')
        # One package to build, in place of the release plan.
        Set-Content (Join-Path $root 'ci' 'packages.ps1') @'
function Get-BuildPlan { @{ Name = 'a'; Version = '1.0.0'; Path = 'a' } }
function Get-Packages { }
function Get-ReleasePlan { }
'@
        Set-Content (Join-Path $root 'python' $Calls) `
            'Set-Content seen.txt "$env:PIP_RETRIES"; $global:LASTEXITCODE = 0'
        $env:PIP_RETRIES = $Value
        Push-Location $root
        try {
            pwsh -NoProfile -File (Join-Path 'ci' $Script) @Arguments | Out-Null
            Get-Content seen.txt
        } finally {
            Pop-Location
        }
    }
}

AfterAll {
    $env:PIP_RETRIES = $script:Before
}

Describe '<Script>' -ForEach @(
    @{ Script = 'install-package.ps1'; Calls = 'install-package.ps1'; Arguments = @() }
    @{ Script = 'build-package.ps1'; Calls = 'build-package-pypi.ps1'; Arguments = @('-RepoName', 'repo') }
    @{ Script = 'publish-package.ps1'; Calls = 'publish-package-pypi.ps1'; Arguments = @('-RepoName', 'repo', '-OrgName', 'org') }
) {
    It 'has pip try again ten times' {
        Get-RetriesSeen $Script $Calls '' $Arguments | Should -Be '10'
    }

    It 'keeps a number that is already set' {
        Get-RetriesSeen $Script $Calls '0' $Arguments | Should -Be '0'
    }
}
