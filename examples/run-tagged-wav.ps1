# Verify the external models locally; start a worker only with -Run.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Bundle,
    [Parameter(Mandatory)][string]$Registry,
    [Parameter(Mandatory)][string]$First,
    [Parameter(Mandatory)][string]$Second,
    [Parameter(Mandatory)][string]$NewDirectory,
    [string]$ModelRoot,
    [string]$Sounds,
    [string]$Executable,
    [switch]$Run
)
$ErrorActionPreference = 'Stop'
$root = (Get-Item -LiteralPath $Bundle).FullName
$config = Get-Content -Raw -Encoding UTF8 -LiteralPath (
    Join-Path $root 'config/native-package.example.json'
) | ConvertFrom-Json
$profile = $config.model_profiles.'ru-stress-b048'
if (-not $profile -or $profile.text_render_capability -ne 'explicit_combining_stress') {
    throw 'The runtime must supply the ru-stress-b048 profile'
}
if (-not $ModelRoot) { $ModelRoot = Join-Path $root $config.model_root }
$models = (Get-Item -LiteralPath $ModelRoot).FullName
$talker = Join-Path $models $profile.talker_model
$codec = Join-Path $models $profile.codec_model
$check = @{
    TalkerModel = $talker
    CodecModel = $codec
    TalkerSha256 = $profile.model_download.talker_sha256
    CodecSha256 = $profile.model_download.codec_sha256
}
& (Join-Path $root 'scripts/ensure-native-models.ps1') @check -RequireHash -Offline

$registryPath = (Get-Item -LiteralPath $Registry).FullName
$voices = (Get-Content -LiteralPath $registryPath -Raw -Encoding UTF8 | ConvertFrom-Json).voices
if ($First -ceq $Second -or $First -cnotin $voices.voice_id -or $Second -cnotin $voices.voice_id) {
    throw 'Supply two distinct registered voice IDs'
}
if (Test-Path -LiteralPath $NewDirectory) { throw 'Output directory must not exist' }
$cmdArgs = @($root, $talker, $codec, $registryPath, $First, $Second, $NewDirectory)
if ($Sounds) { $cmdArgs += (Get-Item -LiteralPath $Sounds).FullName }
if (-not $Run) {
    Write-Output 'Model hashes and voice IDs verified. No process started.'
    return
}
if (-not $Executable) { throw 'Pass -Executable with -Run' }
& (Get-Item -LiteralPath $Executable).FullName @cmdArgs
if ($LASTEXITCODE -ne 0) { throw "tagged_wav exited with $LASTEXITCODE" }
