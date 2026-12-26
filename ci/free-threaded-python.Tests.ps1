# Tests that .github/workflows/free-threaded-python.yml takes the free Lite
# data files from the one shared copy that common-ci's Nightly Shared Assets
# workflow downloads each day, restored in each job that tests by common-ci's
# fetch-assets step, rather than any job downloading them from the links in
# the data submodule or keeping them in this repository's Actions cache.
# The workflow is read as text, as the runners have no YAML module.

BeforeAll {
    $script:Workflow = Join-Path $PSScriptRoot '..' '.github' 'workflows' `
        'free-threaded-python.yml'
    $lines = @(Get-Content -LiteralPath $script:Workflow)
    $script:Text = $lines -join "`n"

    # Each job's lines, by the job's name, from the two-space keys under jobs.
    $script:Jobs = [ordered]@{}
    $inJobs = $false
    $name = $null
    foreach ($line in $lines) {
        if ($line -match '^\S') {
            $inJobs = $line -match '^jobs:\s*$'
            $name = $null
            continue
        }
        if (-not $inJobs) { continue }
        if ($line -match '^  ([\w-]+):\s*$') {
            $name = $Matches[1]
            $script:Jobs[$name] = [System.Collections.Generic.List[string]]::new()
            continue
        }
        if ($name) { $script:Jobs[$name].Add($line) }
    }

    # The text of the step that uses the action given, from its "- name:" or
    # "- uses:" line to the next step.
    function Get-Step([string]$Job, [string]$Uses) {
        $steps = @()
        $current = $null
        foreach ($line in $script:Jobs[$Job]) {
            if ($line -match '^      - ') {
                if ($null -ne $current) { $steps += , $current }
                $current = [System.Collections.Generic.List[string]]::new()
            }
            if ($null -ne $current) { $current.Add($line) }
        }
        if ($null -ne $current) { $steps += , $current }
        return @($steps | Where-Object {
                ($_ -join "`n") -match "(?m)uses:\s*$([regex]::Escape($Uses))(@|\s*$)" })
    }

    function Get-Value($Step, [string]$Key) {
        foreach ($line in $Step) {
            if ($line -match "^\s+$Key\:\s*(.+?)\s*$") { return $Matches[1] }
        }
    }

    $script:Testing = @($script:Jobs.Keys | Where-Object {
            ($script:Jobs[$_] -join "`n") -match 'pytest' })
    $script:FreeFiles = @('51Degrees-LiteV4.1.hash', '20000 Evidence Records.yml',
        '51Degrees-IPIV4AsnIpiV41.ipi', '51Degrees-LiteIpiV41.ipi')
}

Describe 'free-threaded-python.yml' {
    It 'never downloads from the links in the data submodule' {
        $script:Text | Should -Not -Match 'get-data-files'
    }

    It 'keeps nothing in the Actions cache and runs no prefetch' {
        $script:Text | Should -Not -Match 'actions/cache|prefetch_assets'
    }

    It 'hands no step every secret, so GitHub does not hold its runs' {
        # GitHub holds each run of a workflow that hands every secret to a
        # step for approval, and the run never starts on its own.
        $script:Text | Should -Not -Match 'toJSON\(\s*secrets\s*\)'
    }

    It 'restores the free files from the shared copy in each job that runs the tests' {
        $script:Testing.Count | Should -BeGreaterThan 0
        foreach ($testing in $script:Testing) {
            $restore = @(Get-Step $testing '51Degrees/common-ci/actions/fetch-assets')
            $restore.Count | Should -Be 1
            $text = $restore[0] -join "`n"
            foreach ($file in $script:FreeFiles) {
                $text | Should -Match "(?m)^\s+$([regex]::Escape($file))\s*$"
            }
            # The free files need no key, and nothing is downloaded or kept.
            $text | Should -Not -Match 'encryption-key|cache:|lazy:'
            $jobText = $script:Jobs[$testing] -join "`n"
            $jobText.IndexOf('common-ci/actions/fetch-assets') |
                Should -BeLessThan $jobText.IndexOf('- name: Put the free data files where the tests look for them')
        }
    }
    It 'puts each free data file the tests use in place from the assets' {
        foreach ($testing in $script:Testing) {
            $text = $script:Jobs[$testing] -join "`n"
            foreach ($file in '51Degrees-LiteV4.1.hash', '20000 Evidence Records.yml',
                '51Degrees-IPIV4AsnIpiV41.ipi', '51Degrees-LiteIpiV41.ipi') {
                $text | Should -Match ([regex]::Escape("assets/$file"))
            }
            $text | Should -Match ([regex]::Escape('51Degrees-LiteV41.ipi'))
        }
    }

    It 'writes the package versions before it installs the packages from this checkout' {
        foreach ($testing in $script:Testing) {
            $text = $script:Jobs[$testing] -join "`n"
            $write = $text.IndexOf('./ci/write-package-versions.ps1')
            $install = $text.IndexOf('-e pipeline/')
            $write | Should -BeGreaterThan -1
            $install | Should -BeGreaterThan $write
        }
    }

    It 'checks out the release tags and common-ci, which the versions are worked out from' {
        foreach ($testing in $script:Testing) {
            $checkouts = @(Get-Step $testing 'actions/checkout')
            $own = @($checkouts | Where-Object {
                    -not (Get-Value $_ 'repository') })
            $own.Count | Should -Be 1
            Get-Value $own[0] 'fetch-depth' | Should -Be '0'
            $commonCi = @($checkouts | Where-Object {
                    (Get-Value $_ 'repository') -eq '51Degrees/common-ci' })
            $commonCi.Count | Should -Be 1
            $path = Get-Value $commonCi[0] 'path'
            ($script:Jobs[$testing] -join "`n") |
                Should -Match "(?m)^\s+_51DEGREES_COMMON_CI_DIR:.*$([regex]::Escape($path))"
        }
    }

    It 'installs each pipeline package the on-premise tests install from this checkout' {
        # The tests here import what the package's tox.ini installs, so a
        # package the job leaves out fails the tests on a missing module.
        $tox = Join-Path $PSScriptRoot '..' 'device-detection' `
            'fiftyone_devicedetection_onpremise' 'tox.ini'
        $packages = @([regex]::Matches((Get-Content -LiteralPath $tox -Raw),
                '-e\.\./\.\./pipeline/(?<name>[\w]+)/') |
            ForEach-Object { $_.Groups['name'].Value })
        $packages.Count | Should -BeGreaterThan 0
        foreach ($testing in $script:Testing) {
            $text = $script:Jobs[$testing] -join "`n"
            foreach ($package in $packages) {
                $text | Should -Match ([regex]::Escape("-e pipeline/$package") + '\b') `
                    -Because "the on-premise tox.ini installs $package"
            }
        }
    }

    It 'fails the install step when pip fails' {
        foreach ($testing in $script:Testing) {
            $text = $script:Jobs[$testing] -join "`n"
            $text | Should -Match ('- name: Install the packages the tests use' +
                '\s*\n(\s+\S.*\n)*?\s+\$PSNativeCommandUseErrorActionPreference = \$true')
        }
    }

    It 'sets <Variable> to the restored <File> before the tests run' -ForEach @(
        @{ Variable = '_51DEGREES_DD_PATH'; File = '51Degrees-LiteV4.1.hash' }
        @{ Variable = '_51DEGREES_IPI_PATH'; File = '51Degrees-LiteV41.ipi' }
    ) {
        foreach ($testing in $script:Testing) {
            $text = $script:Jobs[$testing] -join "`n"
            $placed = $text.IndexOf(
                '- name: Put the free data files where the tests look for them')
            $placed | Should -BeGreaterThan -1
            $set = [regex]::Match($text, ('(?m)^\s+\$env:' + $Variable +
                    '\s*=\s*\(Resolve-Path cxx/data/[\w-]+/' +
                    [regex]::Escape($File) + '\)\.Path\s*$'))
            $set.Success | Should -BeTrue
            $set.Index | Should -BeGreaterThan $placed
            $set.Index | Should -BeLessThan $text.IndexOf('python -m pytest')
        }
    }
}
