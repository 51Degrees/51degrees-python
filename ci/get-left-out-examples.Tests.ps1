# Tests for ci/get-left-out-examples.ps1, which leaves out of a run against the
# published packages the tests that need a change not yet released.

Describe 'get-left-out-examples.ps1' {
    BeforeAll {
        # The scripts add to the run's summary, and a test's answers don't
        # belong there.
        $script:Summary = $env:GITHUB_STEP_SUMMARY
        $env:GITHUB_STEP_SUMMARY = ''
        $script:Script = Join-Path $PSScriptRoot 'get-left-out-examples.ps1'

        # A list of the tests' own, as the real one is empty when every
        # change is released. It names the first test that is in a class.
        $script:Examples = 'device-detection/fiftyone_devicedetection_examples'
        $found = Get-ChildItem -Recurse -Filter 'test_*.py' `
            (Join-Path $PSScriptRoot '..' $script:Examples) |
            Sort-Object FullName |
            Select-String -Pattern '^\s+def (test_\w+)\(' | Select-Object -First 1
        $class = Get-Content $found.Path -TotalCount $found.LineNumber |
            Select-String -Pattern '^class (\w+)' | Select-Object -Last 1
        $root = Resolve-Path (Join-Path $PSScriptRoot '..' $script:Examples)
        $file = [IO.Path]::GetRelativePath($root, $found.Path) -replace '\\', '/'
        $script:Entry = [pscustomobject]@{
            Package = 'fiftyone_devicedetection_onpremise'
            Until = '4.6.2'
            Path = $script:Examples
            Test = "${file}::$($class.Matches[0].Groups[1].Value)" +
                "::$($found.Matches[0].Groups[1].Value)"
            Needs = 'a change'
        }
        $script:OwnList = Join-Path $TestDrive 'own.json'
        ConvertTo-Json @($script:Entry) | Set-Content $script:OwnList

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

    It 'leaves out a listed test while its package has the older version' {
        Get-LeftOut '4.6.2' $script:Examples $script:OwnList |
            Should -Be $script:Entry.Test
    }

    It 'fails for a test with <Name>' -ForEach @(
        @{ Name = 'no class'; Replace = '::\w+::'; With = '::' }
        @{ Name = 'a wrong class'; Replace = '::\w+::'; With = '::Another::' }
        @{ Name = 'part of its class'; Replace = '::(\w+)\w::'; With = '::$1::' }
    ) {
        $list = Join-Path $TestDrive 'list.json'
        $entry = $script:Entry.PSObject.Copy()
        $entry.Test = $entry.Test -replace $Replace, $With
        ConvertTo-Json @($entry) | Set-Content $list
        { Get-LeftOut '4.6.2' $entry.Path $list } | Should -Throw '*and not in*'
    }

    It 'leaves out nothing with a later version' {
        Get-LeftOut '4.6.10' $script:Examples $script:OwnList |
            Should -BeNullOrEmpty
    }

    It 'leaves out nothing of examples with no entry' {
        Get-LeftOut '4.6.2' `
            'ip-intelligence/fiftyone_ipintelligence_examples' `
            $script:OwnList |
            Should -BeNullOrEmpty
    }

    It 'fails for a test that is not there' {
        $list = Join-Path $TestDrive 'list.json'
        $entry = $script:Entry.PSObject.Copy()
        $entry.Test = $entry.Test + '_renamed'
        ConvertTo-Json @($entry) | Set-Content $list
        { Get-LeftOut '4.6.2' $entry.Path $list } | Should -Throw '*_renamed*'
    }

    It 'finds every test the real list names' {
        $real = Join-Path $PSScriptRoot 'unreleased-examples.json'
        foreach ($group in Get-Content -Raw $real | ConvertFrom-Json |
                Group-Object Path) {
            Get-LeftOut '0.0.1' $group.Name $real |
                Should -Be $group.Group.Test
        }
    }
}
