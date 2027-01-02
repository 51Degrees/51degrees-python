param (
    [Parameter(Mandatory)][string]$RepoName,
    [Parameter(Mandatory)][string]$OrgName,
    [bool]$DryRun = $false
)
$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $true
. (Join-Path $PSScriptRoot 'packages.ps1')
. (Join-Path $PSScriptRoot 'pip-retries.ps1')

# The plan is read before anything is tagged, because the tags made below
# change what the plan would say.
$plan = @(Get-ReleasePlan $RepoName)

# The build makes every package, at its released version where it isn't
# planned, so that the tests have them all. Only the planned ones go up. With
# no plan, which happens only if another run released HEAD first, every file
# is a released version, which --skip-existing skips, as before.
$unplanned = $plan.Count -gt 0 ? @(Get-UnplannedDistributions 'package' $plan) : @()
foreach ($file in $unplanned) {
    Write-Output "Not uploading $($file.Name), built only for the tests"
    Remove-Item $file.FullName
}

./python/publish-package-pypi.ps1 -DryRun $DryRun

# One tag and one GitHub release per package, '<package>/<version>', in place
# of common-ci's single tag, which would name no package. The notes list the
# commits that touched the package's folders since its last release.
foreach ($release in $plan) {
    $tag = "$($release.Name)/$($release.Version)"
    git -C $RepoName tag $tag
    if ($DryRun -eq $true) {
        Write-Output "Dry run - tagged '$tag' locally, not pushed, no release made"
        continue
    }
    git -C $RepoName push origin $tag

    $notes = "$($release.Name) $($release.Version): $($release.Reason)."
    # A first release has no previous tag, and listing its whole history,
    # imported from the product's old repository, would bury the release.
    if ($null -ne $release.Previous) {
        $package = Get-Packages $RepoName | Where-Object Name -eq $release.Name
        $range = "$($release.Name)/$($release.Previous)..HEAD"
        $commits = git -C $RepoName log --format='- %s (%h)' $range `
            -- (Get-PackagePaths $package)
        if ($commits) {
            $notes += "`n`n" + ($commits -join "`n")
        }
    }
    gh -R "$OrgName/$RepoName" release create $tag --verify-tag `
        --title "$($release.Name) $($release.Version)" --notes $notes
}

# Tells common-ci's publish not to add its own single tag and release.
$global:SkipUpdateTag = $true
