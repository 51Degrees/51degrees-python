# Tests for ci/get-published-versions.ps1, which chooses the version of each
# published package that the examples are tested against.
#
# Each test runs a copy of the script beside a packages.json of its own, with
# the tags of the repository and the answers of PyPI that the test gives.

Describe 'get-published-versions.ps1' {
    BeforeAll {
        # The scripts add to the run's summary, and a test's answers don't
        # belong there.
        $script:Summary = $env:GITHUB_STEP_SUMMARY
        $env:GITHUB_STEP_SUMMARY = ''
        $script:Source = Join-Path $PSScriptRoot 'get-published-versions.ps1'

        # Runs the script in a PowerShell of its own, because it can exit.
        # Answers is the version PyPI has of each package. A package that is
        # not in it is answered with Status.
        function Invoke-Script {
            param (
                [string[]]$Packages, [hashtable]$Answers,
                [string[]]$Tags = @(), [int]$Status = 404,
                [string]$Version = '', [string]$Commit = ''
            )
            $folder = Join-Path ([IO.Path]::GetTempPath()) `
                ([Guid]::NewGuid().ToString())
            $null = New-Item -ItemType Directory $folder
            try {
                Copy-Item $script:Source $folder
                ConvertTo-Json @($Packages | ForEach-Object {
                    @{ Name = $_; Publish = $true }
                }) | Set-Content (Join-Path $folder 'packages.json')
                $settings = Join-Path $folder 'settings.json'
                @{ Answers = $Answers; Tags = $Tags; Status = $Status } |
                    ConvertTo-Json | Set-Content $settings
                $runner = Join-Path $folder 'runner.ps1'
                Set-Content $runner @'
param ($Settings, $Script, $Version, $Commit, $Destination)
$global:LASTEXITCODE = 0
$global:Given = Get-Content -Raw $Settings | ConvertFrom-Json -AsHashtable
function global:git { $global:Given.Tags }
function global:Start-Sleep { }
function global:Invoke-RestMethod([string]$Uri, $Headers) {
    $name = $Uri -replace '^https://pypi.org/(pypi|simple)/' -replace '/.*$'
    $version = $global:Given.Answers[$name]
    if (-not $version) {
        $response = [Net.Http.HttpResponseMessage]::new($global:Given.Status)
        throw [Microsoft.PowerShell.Commands.HttpResponseException]::new(
            "PyPI answered $($global:Given.Status)", $response)
    }
    if ($Uri -match '/simple/') { return @{ versions = @($version) } }
    @{ info = @{ version = $version } }
}
& $Script -Version $Version -PublishedCommit $Commit `
    -Destination $Destination -WaitSeconds 0
# As a workflow step does, after the script it runs.
exit $LASTEXITCODE
'@
                $list = Join-Path $folder 'published.txt'
                $log = pwsh -NoProfile -File $runner $settings `
                    (Join-Path $folder 'get-published-versions.ps1') `
                    $Version $Commit $list 2>&1 | Out-String
                [pscustomobject]@{
                    Code = $LASTEXITCODE
                    Log = $log
                    Pins = if (Test-Path $list) { @(Get-Content $list) }
                }
            } finally {
                Remove-Item -Recurse -Force $folder
            }
        }
    }

    AfterAll {
        $env:GITHUB_STEP_SUMMARY = $script:Summary
    }

    It 'pins each package to its latest version' {
        $run = Invoke-Script -Packages 'a_core', 'a_web' `
            -Answers @{ 'a-core' = '4.6.2'; 'a-web' = '4.6.1' }
        $run.Code | Should -Be 0 -Because $run.Log
        $run.Pins | Should -Be 'a-core==4.6.2', 'a-web==4.6.1'
    }

    It 'leaves out a package that has never been released' {
        $run = Invoke-Script -Packages 'a_core', 'a_new' `
            -Answers @{ 'a-core' = '4.6.2' } -Tags "1`trefs/tags/a_core/4.6.2"
        $run.Code | Should -Be 0 -Because $run.Log
        $run.Pins | Should -Be 'a-core==4.6.2'
        $run.Log | Should -Match 'a-new has never been released'
    }

    It 'leaves it out when a version is given for every package' {
        $run = Invoke-Script -Packages 'a_core', 'a_new' -Version '4.6.1' `
            -Answers @{ 'a-core' = '4.6.2' } -Tags "1`trefs/tags/a_core/4.6.1"
        $run.Code | Should -Be 0 -Because $run.Log
        $run.Pins | Should -Be 'a-core==4.6.1'
    }

    It 'fails when a package with a release tag is not on PyPI' {
        $run = Invoke-Script -Packages 'a_core', 'a_new' `
            -Answers @{ 'a-core' = '4.6.2' } -Tags "1`trefs/tags/a_new/4.7.0"
        $run.Code | Should -Not -Be 0
        $run.Log | Should -Match 'a-new has a release tag'
    }

    It 'fails when PyPI gives another error for a new package' {
        $run = Invoke-Script -Packages 'a_core', 'a_new' `
            -Answers @{ 'a-core' = '4.6.2' } -Status 503
        $run.Code | Should -Not -Be 0
        $run.Log | Should -Match '503'
    }

    It 'pins what a publish released to the version its tag names' {
        $run = Invoke-Script -Packages 'a_core', 'a_web' -Commit 'abc' `
            -Answers @{ 'a-core' = '4.7.0'; 'a-web' = '4.6.2' } `
            -Tags "abc`trefs/tags/a_core/4.7.0", "def`trefs/tags/a_web/4.6.2"
        $run.Code | Should -Be 0 -Because $run.Log
        $run.Pins | Should -Be 'a-core==4.7.0', 'a-web==4.6.2'
    }

    It 'fails when PyPI does not list what a publish released' {
        $run = Invoke-Script -Packages 'a_core' -Commit 'abc' `
            -Answers @{ 'a-core' = '4.6.2' } -Tags "abc`trefs/tags/a_core/4.7.0"
        $run.Code | Should -Not -Be 0
        $run.Log | Should -Match 'did not list'
    }
}
