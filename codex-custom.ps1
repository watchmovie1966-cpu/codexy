$ErrorActionPreference = 'Stop'
$forwardedArguments = @($args)
# A private authenticated backend keeps resume on the patched server.
& python (Join-Path $PSScriptRoot 'scripts\launch.py') @forwardedArguments
exit $LASTEXITCODE
