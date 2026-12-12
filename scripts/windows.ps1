[CmdletBinding()]
param(
    [ValidateSet('Dev', 'Package')]
    [string] $Mode = 'Package'
)

$ErrorActionPreference = 'Stop'

function Invoke-Checked {
    param([string] $Executable)
    & $Executable @args
    if ($LASTEXITCODE -ne 0) {
        throw "$Executable exited with code $LASTEXITCODE."
    }
}

$root = Split-Path -Parent $PSScriptRoot
if ($Mode -eq 'Package') {
    $config = Get-Content -LiteralPath (Join-Path $root 'frontend/src-tauri/tauri.conf.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($env:GITHUB_REF_TYPE -eq 'tag' -and $env:GITHUB_REF_NAME -cne "v$($config.version)") {
        throw "Release tag $env:GITHUB_REF_NAME does not match installer version $($config.version)."
    }
}
$tools = Join-Path $root '.tools'
$uv = Get-Command uv -CommandType Application -ErrorAction SilentlyContinue
$uvPath = if ($uv) {
    $uv.Source
} elseif (Test-Path -LiteralPath (Join-Path $tools 'uv')) {
    (Get-ChildItem -LiteralPath (Join-Path $tools 'uv') -File -Recurse -Filter uv.exe |
        Select-Object -First 1).FullName
}
if (-not $uvPath) { throw 'Install uv or put its Windows binary under .tools/uv.' }

$settings = @{
    COREPACK_HOME = Join-Path $tools 'corepack'
    UV_CACHE_DIR = Join-Path $tools 'uv-cache'
    UV_PYTHON_INSTALL_DIR = Join-Path $tools 'python'
    PYINSTALLER_CONFIG_DIR = Join-Path $tools 'pyinstaller-cache'
    UV_PROJECT_ENVIRONMENT = Join-Path $root 'backend/.venv'
    PATH = $env:Path
}
if (Test-Path -LiteralPath (Join-Path $tools 'cargo/bin/cargo.exe')) {
    $settings.CARGO_HOME = Join-Path $tools 'cargo'
    $settings.RUSTUP_HOME = Join-Path $tools 'rustup'
    $settings.PATH = (Join-Path $settings.CARGO_HOME 'bin') + ';' + $env:Path
}
if ($Mode -eq 'Package') {
    $settings.UV_PROJECT_ENVIRONMENT = Join-Path $tools 'pack-venv'
    $settings.CARGO_TARGET_DIR = Join-Path $root 'frontend/src-tauri/target'
}

$previous = @{}
foreach ($name in $settings.Keys) {
    $previous[$name] = [Environment]::GetEnvironmentVariable($name)
    [Environment]::SetEnvironmentVariable($name, $settings[$name])
}
try {
    if ($Mode -eq 'Dev') {
        Invoke-Checked $uvPath sync --project (Join-Path $root 'backend') --locked
    } else {
        Invoke-Checked $uvPath sync --project (Join-Path $root 'backend') --locked `
            --no-default-groups --group build --managed-python --python cpython-3.12-windows-x86_64-none
        $python = Join-Path $env:UV_PROJECT_ENVIRONMENT 'Scripts/python.exe'
        $base = Invoke-Checked $python -I -B -c 'import sys; print(sys.base_prefix)'
        # PyInstaller resolves runtime DLLs from the managed Python installation.
        $env:Path = (Join-Path $base 'DLLs') + ';' + $base + ';' + $env:Path
        Push-Location -LiteralPath (Join-Path $root 'backend')
        try {
            Invoke-Checked $python -I -B -m PyInstaller --clean --noconfirm issac-backend.spec
        } finally {
            Pop-Location
        }
        Invoke-Checked $python -I -B (Join-Path $root 'backend/tests/smoke_backend.py')
    }
    Push-Location -LiteralPath (Join-Path $root 'frontend')
    try {
        Invoke-Checked corepack pnpm install --frozen-lockfile --store-dir (Join-Path $tools 'pnpm-store')
        if ($Mode -eq 'Dev') {
            Invoke-Checked corepack pnpm exec tauri dev
        } else {
            $target = 'x86_64-pc-windows-msvc'
            Invoke-Checked corepack pnpm exec tauri build --ci --target $target `
                --config src-tauri/tauri.release.conf.json '--' --locked

            $name = "$($config.productName)_$($config.version)_x64-setup.exe"
            $installer = Join-Path $env:CARGO_TARGET_DIR "$target/release/bundle/nsis/$name"
            $exportDir = Join-Path $root 'dist'
            $export = Join-Path $exportDir $name
            $null = New-Item -ItemType Directory -Path $exportDir -Force
            Copy-Item -LiteralPath $installer -Destination $export -Force
            Write-Host "Installer $export"
            Write-Host "SHA-256 $((Get-FileHash -LiteralPath $export -Algorithm SHA256).Hash)"
            if ($env:GITHUB_OUTPUT) {
                Add-Content -LiteralPath $env:GITHUB_OUTPUT -Value "installer=$export" -Encoding utf8
            }
        }
    } finally {
        Pop-Location
    }
} finally {
    foreach ($name in $previous.Keys) {
        [Environment]::SetEnvironmentVariable($name, $previous[$name])
    }
}
