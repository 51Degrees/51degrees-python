# Tests for ci/get-left-out-examples.ps1, which leaves out of a run against the
# published packages the tests that need a change not yet released.

Describe 'get-left-out-examples.ps1' {
    BeforeAll {
        # The scripts add to the run's summary, and a test's answers don't
        # belong there.
        $script:Summary = $env:GITHUB_STEP_SUMMARY
        $env:GITHUB_STEP_SUMMARY = ''
        $script:Script = Join-Path $PSScriptRoot 'get-left-out-examples.ps1'
        $script:Entries = Get-Content -Raw (Join-Path $PSScriptRoot `
            'unreleased-examples.json') | ConvertFrom-Json

        function Get-LeftOut([string]$Version, [string]$Path, [string]$List) {
            $published = Join-Path $TestDrive 'published.txt'
            Get-Content -Raw (Join-Path $PSScriptRoot 'packages.json') |
                ConvertFrom-Json |
                ForEach-Object { "$($_.Name -replace '_', '-')==$Version" } |
                Set-Content $published
            $given = @{ Published = $published; Path = $Path }
            if ($List) { $given.List = $List }
            @(& $script:Script @given 6>$null)
        }
    }

    AfterAll {
        $env:GITHUB_STEP_SUMMARY = $script:Summary
    }

    It 'leaves out each listed test while its package has the older version' {
        foreach ($group in $script:Entries | Group-Object Path) {
            Get-LeftOut '4.6.2' $group.Name | Should -Be $group.Group.Test
        }
    }

    It 'leaves out nothing with a later version' {
        foreach ($group in $script:Entries | Group-Object Path) {
            Get-LeftOut '4.6.10' $group.Name | Should -BeNullOrEmpty
        }
    }

    It 'leaves out nothing of examples with no entry' {
        Get-LeftOut '4.6.2' `
            'ip-intelligence/fiftyone_ipintelligence_examples' |
            Should -BeNullOrEmpty
    }

    It 'fails for a test that is not there' {
        $list = Join-Path $TestDrive 'list.json'
        $entry = $script:Entries[0].PSObject.Copy()
        $entry.Test = $entry.Test + '_renamed'
        ConvertTo-Json @($entry) | Set-Content $list
        { Get-LeftOut '4.6.2' $entry.Path $list } | Should -Throw '*_renamed*'
    }
}
