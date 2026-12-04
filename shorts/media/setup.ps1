$ErrorActionPreference = 'Stop'
$mediaCache = Join-Path $PSScriptRoot '.cache'
$ffmpegVersion = '9.0.2'
$archiveName = "ffmpeg-$ffmpegVersion-essentials_build"
$archive = Join-Path $mediaCache "$archiveName.zip"
$ffmpegExe = Join-Path $mediaCache "$archiveName/bin/ffmpeg.exe"
$ffprobeExe = Join-Path $mediaCache "$archiveName/bin/ffprobe.exe"
$expectedHash = '60f467265b1e312373dbcd92200c2618a74850f98d3d078e94296bb3fa2047ba'

New-Item -ItemType Directory -Force $mediaCache | Out-Null
if (!(Test-Path -LiteralPath $ffmpegExe) -or !(Test-Path -LiteralPath $ffprobeExe)) {
    if (!(Test-Path -LiteralPath $archive) -or (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $expectedHash) {
        curl.exe --fail --location --retry 2 --output $archive "https://www.gyan.dev/ffmpeg/builds/packages/$archiveName.zip"
        if ($LASTEXITCODE -ne 0) { throw 'FFmpeg download failed' }
    }
    if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $expectedHash) {
        throw 'The FFmpeg archive failed SHA-256 verification'
    }
    Expand-Archive -LiteralPath $archive -DestinationPath $mediaCache -Force
}

$env:HYPERFRAMES_CACHE_DIR = Join-Path $mediaCache 'hyperframes'
$env:HYPERFRAMES_CONFIG_DIR = Join-Path $mediaCache 'hyperframes/config'
$env:HYPERFRAMES_NO_TELEMETRY = '1'
Push-Location -LiteralPath $PSScriptRoot
try {
    node (Join-Path $PSScriptRoot 'node_modules/hyperframes/dist/cli.js') browser ensure
    if ($LASTEXITCODE -ne 0) { throw 'HyperFrames browser installation failed' }
} finally {
    Pop-Location
}

$shortsPython = Join-Path $PSScriptRoot '../.venv/Scripts/python.exe'
if (!(Test-Path -LiteralPath $shortsPython)) { throw 'Create the Shorts Python environment before installing the speech model' }
$env:HF_HOME = Join-Path $mediaCache 'huggingface'
$env:HF_HUB_DISABLE_XET = '1'
$env:HF_HUB_DISABLE_TELEMETRY = '1'
$shortsTtsModel = if ($env:SHORTS_TTS_MODEL_DIR) { $env:SHORTS_TTS_MODEL_DIR } else { Join-Path $mediaCache 'supertonic3' }
& $shortsPython -B -c "import sys; from supertonic import TTS; TTS(model='supertonic-3', model_dir=sys.argv[1], auto_download=True, intra_op_num_threads=1, inter_op_num_threads=1)" $shortsTtsModel
if ($LASTEXITCODE -ne 0) { throw 'Supertonic model installation failed' }
