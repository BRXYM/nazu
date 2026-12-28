$ErrorActionPreference = 'Stop'

function Invoke-Checked {
    param([string] $Executable, [string[]] $Arguments)
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Executable exited with code $LASTEXITCODE" }
}

function Copy-Directory {
    param([string] $Source, [string] $Destination)
    & robocopy $Source $Destination /E /NJH /NJS /NFL /NDL /NP /R:1 /W:1
    if ($LASTEXITCODE -ge 8) { throw "Could not copy $Source to $Destination" }
}

Push-Location $PSScriptRoot
try {
    if (-not (Test-Path .runtime\fpcalc)) {
        & "$PSScriptRoot\setup.ps1"
    }
    $python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    Invoke-Checked $python @('-m', 'pip', 'install', '-r', 'requirements.txt', 'pyinstaller==6.22.3')

    Invoke-Checked npm @('--prefix', 'ui', 'ci', '--ignore-scripts', '--no-audit', '--no-fund')
    Invoke-Checked npm @('--prefix', 'ui', 'run', 'build')
    Invoke-Checked node @('ui/node_modules/electron/install.js')
    $sevenZip = Join-Path $PSScriptRoot 'ui\node_modules\7zip-bin\win\x64\7za.exe'
    $nsisVersion = 'nsis-3.0.4.1'
    $nsis = Join-Path $PSScriptRoot ".runtime\$nsisVersion"
    $compiler = Join-Path $nsis 'Bin\makensis.exe'
    if (-not (Test-Path -LiteralPath $compiler)) {
        $archive = "$nsis.7z"
        if (-not (Test-Path -LiteralPath $archive)) {
            Invoke-WebRequest "https://github.com/electron-userland/electron-builder-binaries/releases/download/$nsisVersion/$nsisVersion.7z" `
                -OutFile $archive -TimeoutSec 90
        }
        $knownHash = '54A3228B361D98D749396A511B3E2DAE5E250FEF81BD83F68AB017A4C8A585E50FD2973DDE22A5580A0FF38DD596B6A3F181B5F42567D23F9D0A8FE1511CFDF9'
        if ((Get-FileHash -LiteralPath $archive -Algorithm SHA512).Hash -ine $knownHash) { throw 'NSIS checksum mismatch.' }
        Invoke-Checked $sevenZip @('x', '-y', "-o$nsis", $archive)
    }

    $distRoot = Join-Path $PSScriptRoot 'dist'
    $version = (Get-Content -LiteralPath "$PSScriptRoot\VERSION" -Raw).Trim()
    if ($version -notmatch '^\d+\.\d+\.\d+$') { throw 'Invalid VERSION' }
    $dist = Join-Path $distRoot $version
    $bundle = Join-Path $dist 'Sumi'
    $portableMarker = Join-Path $bundle 'portable.flag'
    $portableZip = Join-Path $dist 'Sumi-Portable-x64.zip'
    foreach ($target in @($distRoot, $dist, $bundle)) {
        $existing = Get-Item -LiteralPath $target -Force -ErrorAction SilentlyContinue
        if ($existing -and ($existing.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "The build output is a redirect: $target"
        }
    }
    foreach ($folder in @('AudioCache', 'data')) {
        if (Test-Path -LiteralPath (Join-Path $bundle $folder)) {
            throw "Runtime data found in the build folder ($folder). Build into a new version directory to preserve user data."
        }
    }
    $work = Join-Path $PSScriptRoot '.runtime\windows-build'
    New-Item -ItemType Directory -Path $work -Force | Out-Null
    $versionInfo = Join-Path $work 'version.txt'
    $template = Get-Content -LiteralPath "$PSScriptRoot\windows\version.txt" -Raw -Encoding UTF8
    $metadata = $template.Replace('@VERSION@', $version).Replace('@TUPLE@', $version.Replace('.', ', ') + ', 0')
    [IO.File]::WriteAllText($versionInfo, $metadata, [Text.UTF8Encoding]::new($false))
    $icon = Join-Path $work 'app.ico'
    & "$PSScriptRoot\windows\make-icon.ps1" -OutputPath $icon
    Invoke-Checked $python @('-m', 'PyInstaller', '--noconfirm', '--onedir', '--windowed', '--noupx',
        '--name', 'Sumi', '--distpath', $dist, '--workpath', "$work\pyinstaller", '--specpath', $work,
        '--collect-submodules', 'winrt', '--exclude-module', 'imageio_ffmpeg',
        '--icon', $icon, '--version-file', $versionInfo, 'main.py')

    $runtime = Join-Path $bundle 'runtime'
    $electron = Join-Path $runtime 'electron'
    New-Item -ItemType Directory -Path $runtime -Force | Out-Null
    Copy-Directory "$PSScriptRoot\ui\dist" "$runtime\ui"
    Copy-Item -LiteralPath 'ui\window.cjs', 'ui\window-state.cjs' -Destination "$runtime\ui"
    $ffmpeg = Get-ChildItem .venv/Lib/site-packages/imageio_ffmpeg/binaries -Filter 'ffmpeg*.exe' | Select-Object -First 1
    Copy-Item -LiteralPath $ffmpeg.FullName -Destination "$runtime\ffmpeg.exe"
    Copy-Item -LiteralPath $icon -Destination $runtime
    Copy-Item -LiteralPath README.md, LICENSE-Biu.md -Destination $bundle
    $fpcalc = Get-ChildItem .runtime\fpcalc -Filter fpcalc.exe -Recurse | Select-Object -First 1
    if (-not $fpcalc) { throw 'Chromaprint was not found. Run setup.ps1.' }
    New-Item -ItemType Directory -Path "$runtime\fpcalc" -Force | Out-Null
    Copy-Item -LiteralPath $fpcalc.FullName -Destination "$runtime\fpcalc\fpcalc.exe"
    if (Test-Path .runtime\capture.exe) { Copy-Item -LiteralPath .runtime\capture.exe -Destination $runtime }

    Copy-Directory "$PSScriptRoot\ui\node_modules\electron\dist" $electron
    Copy-Item -LiteralPath 'ui\shell.cjs' -Destination "$runtime\ui"
    Remove-Item -LiteralPath $portableMarker -Force -ErrorAction SilentlyContinue
    $installer = Join-Path $dist 'Sumi-Setup-x64.exe'
    Invoke-Checked $compiler @('/V2', '/INPUTCHARSET', 'UTF8', "/DVERSION=$version", "/DAPP_FILES=$bundle", "/DPACKAGE_OUT=$installer",
        "$PSScriptRoot\windows\installer.nsi")
    [IO.File]::WriteAllText($portableMarker, "Portable mode. Runtime data is stored in the data folder next to Sumi.exe.`r`n", [Text.UTF8Encoding]::new($false))
    Remove-Item -LiteralPath $portableZip -Force -ErrorAction SilentlyContinue
    Push-Location $dist
    try {
        Invoke-Checked $sevenZip @('a', '-tzip', '-mx=5', '-y', $portableZip, 'Sumi')
    }
    finally {
        Pop-Location
    }
    Get-Item -LiteralPath $installer, $portableZip, "$bundle\Sumi.exe" | Select-Object FullName, Length
}
finally { Pop-Location }
