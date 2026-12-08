# Tests for device-detection/ci/run-performance-tests.ps1.
#
# common-ci runs the script from its own folder, which holds the assets, with
# the product folder as RepoName. Each test lays out such a folder with empty
# stand-ins for the data files, and mocks python, so that what is checked is
# which data file the script measures on, not the measurement itself. Only
# the TAC data file is ever measured.

BeforeAll {
    $script:Script = Join-Path $PSScriptRoot '..' 'device-detection' 'ci' `
        'run-performance-tests.ps1'

    # The name of the file given to the console benchmark as an option.
    function Get-FileArgument([object[]]$Arguments, [string]$Option) {
        $index = [Array]::IndexOf($Arguments, $Option)
        if ($index -lt 0) {
            return $null
        }
        return Split-Path -Leaf $Arguments[$index + 1]
    }

    # The name of the file given to the console benchmark as --data_file.
    function Get-DataFileArgument([object[]]$Arguments) {
        return Get-FileArgument $Arguments '--data_file'
    }
}

Describe 'device-detection run-performance-tests.ps1' {

BeforeEach {
    $script:CommonCi = Join-Path ([IO.Path]::GetTempPath()) `
        ([Guid]::NewGuid().ToString())
    $script:Assets = New-Item -ItemType Directory -Force `
        (Join-Path $script:CommonCi 'assets')
    $script:Product = (New-Item -ItemType Directory -Force `
        (Join-Path $script:CommonCi 'device-detection')).FullName
    foreach ($name in '51Degrees-LiteV4.1.hash', 'TAC-HashV41.hash',
            '20000 Evidence Records.yml') {
        Set-Content (Join-Path $script:Assets $name) ''
    }

    # The console benchmark writes its summary where --json_output says.
    Mock python {
        $index = [Array]::IndexOf($args, '--json_output')
        if ($index -ge 0) {
            '{ "DetectionsPerSecond": 1, "MsPerDetection": 1 }' |
                Set-Content $args[$index + 1]
        }
    }

    Push-Location $script:CommonCi
}

AfterEach {
    Pop-Location
    Remove-Item -Recurse -Force $script:CommonCi
}

It 'fails rather than measuring another file when the TAC file is absent' {
    Remove-Item (Join-Path $script:Assets 'TAC-HashV41.hash')

    { & $script:Script -RepoName $script:Product -Name 'test' } |
        Should -Throw '*TAC-HashV41.hash*'
    Should -Invoke python -Times 0 -Exactly
}

It 'fails rather than skipping when the evidence is absent' {
    Remove-Item (Join-Path $script:Assets '20000 Evidence Records.yml')

    { & $script:Script -RepoName $script:Product -Name 'test' } |
        Should -Throw '*20000 Evidence Records.yml*'
    Should -Invoke python -Times 0 -Exactly
}

It 'measures both benchmarks on the TAC file' {
    $output = & $script:Script -RepoName $script:Product -Name 'test' |
        Out-String

    # The console benchmark takes the data file as an option, and the tiers
    # its loaded data set may report, being the paid ones only.
    Should -Invoke python -Times 1 -Exactly -ParameterFilter {
        (Get-DataFileArgument $args) -eq 'TAC-HashV41.hash' -and
            $args[[Array]::IndexOf($args, '--allowed_tiers') + 1] -eq
                'TAC,Enterprise'
    }
    # The web benchmark takes the data file and then the evidence.
    Should -Invoke python -Times 1 -Exactly -ParameterFilter {
        $args -contains '--output' -and
            (Split-Path -Leaf $args[1]) -eq 'TAC-HashV41.hash'
    }
    # Nothing is given the Lite file, although it is in the assets.
    Should -Invoke python -Times 0 -Exactly -ParameterFilter {
        ($args | Where-Object { "$_" -like '*LiteV4.1.hash' }).Count -gt 0
    }
    $output | Should -Match 'Web performance tests on TAC-HashV41\.hash'
    $output | Should -Match 'Console performance tests on TAC-HashV41\.hash'
    Join-Path $script:Product 'test-results' 'performance-summary' `
        'results_test.json' | Should -Exist
}

It 'gives both benchmarks the YAML evidence' {
    & $script:Script -RepoName $script:Product -Name 'test' | Out-Null

    # The console benchmark takes the evidence as an option.
    Should -Invoke python -Times 1 -Exactly -ParameterFilter {
        (Get-FileArgument $args '--evidence_file') -eq '20000 Evidence Records.yml'
    }
    # The web benchmark takes the data file and then the evidence.
    Should -Invoke python -Times 1 -Exactly -ParameterFilter {
        $args -contains '--output' -and
            (Split-Path -Leaf $args[2]) -eq '20000 Evidence Records.yml'
    }
}

It 'runs the console benchmark on 4 threads, as .NET and Java do' {
    $output = & $script:Script -RepoName $script:Product -Name 'test' |
        Out-String

    # Passed although it is the benchmark's default, so the log shows it.
    Should -Invoke python -Times 1 -Exactly -ParameterFilter {
        $index = [Array]::IndexOf($args, '--threads')
        $index -ge 0 -and "$($args[$index + 1])" -eq '4'
    }
    $output | Should -Match 'Console performance tests on .* with 4 threads'
}

It 'runs nothing when performance is turned off' {
    & $script:Script -RepoName $script:Product -Name 'test' `
        -RunPerformance $false

    Should -Invoke python -Times 0 -Exactly
}

}
