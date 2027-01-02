# Dot-sourced by dispatch.ps1, and by the step scripts here that call pip
# without it.
#
# pip tries a server that doesn't answer again five times, which takes under
# two minutes. Ten times takes about seven, each wait longer than the last, so
# that a short outage of the package index doesn't fail these steps. A value
# that's already set is kept.
if (-not $env:PIP_RETRIES) {
    $env:PIP_RETRIES = '10'
}
