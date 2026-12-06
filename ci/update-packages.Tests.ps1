# Tests for ci/update-packages.ps1, which changes nothing because nothing in
# this repository pins a version. The second test reads the repository's own
# requirements files, setup.py files, pyproject.toml files and tox.ini files,
# and fails on a pin, so a pin added later comes with a script that moves it.

BeforeAll {
    $script:Root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
    $script:Script = Join-Path $PSScriptRoot 'update-packages.ps1'
}

Describe 'update-packages.ps1' {

    It 'runs as common-ci runs it and changes nothing' {
        $repo = Join-Path $TestDrive 'repository'
        New-Item -ItemType Directory $repo | Out-Null
        git -C $repo init -q
        Set-Content (Join-Path $repo 'requirements.txt') 'flask'
        git -C $repo add -A
        git -C $repo -c user.name=test -c user.email=test@example.com commit -q -m start
        Push-Location $TestDrive
        try {
            $output = & $Script -RepoName 'repository' -OrgName '51degrees' -DryRun $true
        } finally {
            Pop-Location
        }
        $output | Should -Match 'nothing to update'
        git -C $repo status --porcelain | Should -BeNullOrEmpty
    }

    It 'has no version pinned for it to move' {
        # A version with ==, ===, ~=, <= or < anywhere in a requirement,
        # such as flask==2.0 or flask>=1,<2, which pip would hold to rather
        # than take the latest release. A lowest version alone, given with
        # >=, is a requirement of the code, not a pin. A requirement stands
        # alone on a line in a requirements file or a tox.ini deps list, and
        # is quoted in setup.py, pyproject.toml and tox.ini.
        $pin = '^\s*[A-Za-z0-9][A-Za-z0-9_.\-]*\s*(\[[^\]]*\])?\s*[^#]*?(===?|~=|<=?)\s*[0-9]'
        $quoted = '["''][A-Za-z0-9][A-Za-z0-9_.\-]*\s*(\[[^\]]*\])?\s*[^"'']*?(===?|~=|<=?)\s*[0-9][^"'']*["'']'
        $files = git -C $Root ls-files -- '*requirements*.txt' '*setup.py' '*pyproject.toml' '*tox.ini'
        $files | Should -Not -BeNullOrEmpty
        $pins = foreach ($file in $files) {
            $number = 0
            foreach ($line in Get-Content (Join-Path $Root $file)) {
                $number++
                $code = ($line -split '#', 2)[0]
                $bare = $file -like '*requirements*.txt' -or $file -like '*tox.ini'
                if (($bare -and $code -match $pin) -or $code -match $quoted) {
                    "${file}:${number}: $($line.Trim())"
                }
            }
        }
        $pins | Should -BeNullOrEmpty -Because 'update-packages.ps1 would have to move each pin'
    }
}
