param (
    [Parameter(Mandatory)][string]$RepoName,
    [string]$OrgName,
    [bool]$DryRun = $false
)
$ErrorActionPreference = "Stop"

# Called by common-ci's nightly package update, which opens a pull request
# when this changes a file. This repository pins no version for anything to
# move. The requirements files name packages without versions, and each
# package's setup.py gives only the lowest version of a dependency it works
# with, which its comment explains and which only a change to the code moves.
# pip installs the latest version each allows, so a build already takes every
# release as it comes. update-packages.Tests.ps1 fails if a version is pinned,
# so this script cannot be left behind by one.
Write-Output "No package version is pinned in $RepoName, so there is nothing to update."
