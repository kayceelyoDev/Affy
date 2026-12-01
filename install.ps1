param(
    [switch]$Docker,
    [switch]$Demo,
    [switch]$NoRun,
    [int]$Port = 18091
)

$ErrorActionPreference = "Stop"
$Repo = "kayceelyoDev/Affy"
$Image = "ghcr.io/kayceelyodev/affy:latest"

function Find-FreePort([int]$StartPort) {
    for ($p = $StartPort; $p -lt ($StartPort + 100); $p++) {
        $listener = $null
        try {
            $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $p)
            $listener.Start()
            $listener.Stop()
            return $p
        } catch {
            if ($listener) { try { $listener.Stop() } catch {} }
        }
    }
    return $StartPort
}

if ($Docker) {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        Write-Error "Docker is not installed. Re-run without -Docker for native Windows installation."
    }
    docker info *> $null
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Docker daemon is not running. Start Docker Desktop and retry."
    }
    $FreePort = Find-FreePort $Port
    Write-Host "Pulling $Image..."
    docker pull $Image
    $existing = docker ps -a --format "{{.Names}}" | Where-Object { $_ -eq "affy" }
    if ($existing) {
        Write-Host "Replacing existing 'affy' container (preserving affy_data volume)..."
        docker rm -f affy *> $null
    }
    docker run -d `
        --name affy `
        --restart unless-stopped `
        -p "127.0.0.1:${FreePort}:8091" `
        -v affy_data:/app/data `
        $Image | Out-Null

    $Url = "http://127.0.0.1:$FreePort"
    Write-Host ""
    Write-Host "Affy is running at: $Url" -ForegroundColor Green
    Start-Process $Url
    return
}

# Native Dockerless install via uv
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "Installing uv package manager..."
    irm https://astral.sh/uv/install.ps1 | iex
}

$UserLocalBin = Join-Path $env:USERPROFILE ".local\bin"
$UserCargoBin = Join-Path $env:USERPROFILE ".cargo\bin"
foreach ($dir in @($UserLocalBin, $UserCargoBin)) {
    if ((Test-Path $dir) -and ($env:Path -notlike "*$dir*")) {
        $env:Path = "$dir;$env:Path"
    }
}

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Error "Could not locate 'uv' after installation. Restart PowerShell and retry."
}

$WheelUrl = $null
try {
    $release = Invoke-RestMethod -Uri "https://api.github.com/repos/$Repo/releases/latest" -Headers @{ "User-Agent" = "Affy-Installer" } -TimeoutSec 10
    $whl = $release.assets | Where-Object { $_.name -like "*.whl" } | Select-Object -First 1
    if ($whl) {
        $WheelUrl = $whl.browser_download_url
    }
} catch {
    # Fallback to git source install if no release exists yet
}

Write-Host "Installing Affy (Python 3.12 isolated environment)..."
if ($WheelUrl) {
    uv tool install --python 3.12 --force $WheelUrl
} else {
    uv tool install --python 3.12 --force "git+https://github.com/$Repo.git"
}

foreach ($dir in @($UserLocalBin, $UserCargoBin)) {
    if ((Test-Path $dir) -and ($env:Path -notlike "*$dir*")) {
        $env:Path = "$dir;$env:Path"
    }
}

Write-Host ""
Write-Host "Affy installed successfully!" -ForegroundColor Green
Write-Host "Next time, just run: affy"

if (-not $NoRun) {
    $affyArgs = @("--port", "$Port")
    if ($Demo) { $affyArgs += "--demo" }
    & affy @affyArgs
}
