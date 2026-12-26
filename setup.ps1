$ErrorActionPreference = 'Stop'
$FingerprintZip = 'chromaprint-fpcalc-1.6.2-windows-x86_64.zip'
$FingerprintHash = 'b74369726676670af3ab0eadff45f960cf969fdf4a87a971ba37eaf8d530e874'

function Invoke-Checked {
    param([string] $Executable, [string[]] $Arguments)
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Executable exited with code $LASTEXITCODE" }
}

Push-Location $PSScriptRoot
try {
    New-Item -ItemType Directory .runtime -Force | Out-Null
    if (-not (Test-Path .venv/Scripts/python.exe)) {
        Invoke-Checked python @('-m', 'venv', '.venv')
    }
    Invoke-Checked .\.venv\Scripts\python.exe @('-m', 'pip', 'install', '-r', 'requirements.txt')

    if (-not (Get-ChildItem .runtime/fpcalc -Filter fpcalc.exe -Recurse -ErrorAction SilentlyContinue)) {
        $archive = ".runtime/$FingerprintZip"
        if (-not (Test-Path -LiteralPath $archive)) {
            $download = "$archive.download"
            Invoke-WebRequest "https://github.com/acoustid/chromaprint/releases/download/v1.6.2/$FingerprintZip" `
                -OutFile $download -TimeoutSec 90
            if ((Get-FileHash -LiteralPath $download -Algorithm SHA256).Hash -ine $FingerprintHash) {
                throw 'Chromaprint checksum mismatch.'
            }
            Move-Item -LiteralPath $download -Destination $archive
        }
        if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ine $FingerprintHash) {
            throw 'Chromaprint checksum mismatch.'
        }
        Expand-Archive -LiteralPath $archive -DestinationPath .runtime/fpcalc -Force
    }
    $csc = Join-Path $env:SystemRoot 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    if (Test-Path $csc) {
        Invoke-Checked $csc @('/nologo', '/optimize+', '/platform:x64', '/out:.runtime\capture.exe', 'native\ProcessAudio.cs')
    }
    else {
        Write-Warning 'The .NET Framework compiler is unavailable. Process audio capture will be skipped.'
    }

    Invoke-Checked npm @('--prefix', 'ui', 'ci', '--ignore-scripts', '--no-audit', '--no-fund')
    Invoke-Checked node @('ui/node_modules/electron/install.js')
    Invoke-Checked npm @('--prefix', 'ui', 'run', 'build')
    Write-Host 'Ready. Open start.cmd.'
}
finally {
    Pop-Location
}
