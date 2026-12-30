# Tests for ci/check-left-out-examples.ps1.

Describe 'check-left-out-examples.ps1' {
    BeforeAll {
        $script:Script = Join-Path $PSScriptRoot 'check-left-out-examples.ps1'

        # Stands in for pytest, and leaves out each test whose name begins
        # with a --deselect, as pytest does.
        $script:Collect = {
            param($Arguments)
            $left = @($Arguments | ForEach-Object { $_ -replace '^--deselect=', '' })
            @('tests/test_a.py::First::test_one'
              'tests/test_a.py::First::test_one_more'
              'tests/test_a.py::Second::test_two'
              'tests/test_a.py::Second::test_each[1]'
              'tests/test_a.py::Second::test_each[2]'
              'tests/test_b.py::test_alone') |
                Where-Object {
                    $name = $_
                    -not ($left | Where-Object { $_ -and $name.StartsWith($_) })
                }
            ''
            '6 tests collected in 0.01s'
        }

        function Test-LeftOut([string[]]$Tests) {
            & $script:Script -Tests $Tests -Path $TestDrive -Collect $script:Collect
        }
    }

    It 'passes for <_>' -ForEach @(
        'tests/test_a.py::First::test_one_more'
        'tests/test_a.py::Second::test_two'
        'tests/test_a.py::Second::test_each'
        'tests/test_b.py::test_alone'
    ) {
        { Test-LeftOut $_ } | Should -Not -Throw
    }

    It 'passes for no test, and for more than one' {
        { Test-LeftOut @() } | Should -Not -Throw
        { Test-LeftOut 'tests/test_a.py::Second::test_two', 'tests/test_b.py::test_alone' } |
            Should -Not -Throw
    }

    It 'fails for <_>, which is no test' -ForEach @(
        'tests/test_a.py::test_two'
        'tests/test_a.py::First::test_two'
        'tests/test_a.py::Second::test_three'
        'tests/test_c.py::test_alone'
        'tests/test_a.py::Second::test_each[1]'
    ) {
        { Test-LeftOut $_ } | Should -Throw "*$([WildcardPattern]::Escape($_)) is listed, and pytest has no test of that name*"
    }

    It 'fails for a name that leaves out another test too' {
        { Test-LeftOut 'tests/test_a.py::First::test_one' } |
            Should -Throw '*First::test_one_more is not listed*'
    }
}
