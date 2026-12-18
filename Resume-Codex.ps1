param(
    [Parameter(Mandatory = $true)]
    [guid] $SessionId,
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^[A-Za-z0-9_-]+$')]
    [string] $Provider,
    [string] $Model
)

$ErrorActionPreference = 'Stop'
$resumeArguments = @('resume', $SessionId.ToString(), '-c', "model_provider=$Provider")
if ($Model) {
    $resumeArguments += @('--model', $Model)
}
& (Join-Path $PSScriptRoot 'codex-custom.ps1') @resumeArguments
exit $LASTEXITCODE
