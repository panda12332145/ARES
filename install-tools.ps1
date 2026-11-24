<#
  ARES — instalador das ferramentas de análise (idempotente).
  Instala fora do OneDrive, em %USERPROFILE%\.ares\tools
  (não em %LOCALAPPDATA%: quando executado pelo app Claude (MSIX), o Windows redireciona
   AppData para a pasta virtual do pacote e as ferramentas sumiriam fora do app):
    venv\        Python venv com semgrep, pip-audit, pytest, etc. (requirements.txt)
    osv-scanner\ osv-scanner.exe (verificado por SHA256SUMS)
    codeql\      CodeQL bundle (verificado por checksum.txt)
  Ao final grava manifests\tools-registry.yaml.

  Uso:  powershell -ExecutionPolicy Bypass -File .\install-tools.ps1 [-SkipCodeQL] [-Force]
#>
param(
  [switch]$SkipCodeQL,
  [switch]$Force,
  [string]$OsvVersion = "v2.7.1",
  [string]$CodeQLBundle = "codeql-bundle-v2.27.6",
  [double]$MinFreeGBForCodeQL = 3.5
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$Root  = Split-Path -Parent $MyInvocation.MyCommand.Path
$Tools = Join-Path $env:USERPROFILE ".ares\tools"
New-Item -ItemType Directory -Force -Path $Tools | Out-Null
function Write-Step($m) { Write-Host "[ARES] $m" }

function Get-FileSha256($p) { (Get-FileHash -Algorithm SHA256 -Path $p).Hash.ToLower() }
function Invoke-Download($url, $out) {
  Write-Step "download $url"
  & curl.exe -L --fail --retry 3 -sS -o $out $url
  if ($LASTEXITCODE -ne 0) { throw "falha no download: $url" }
}

# ---------- 1. venv + pacotes Python ----------
$venv = Join-Path $Tools "venv"
$py   = Join-Path $venv "Scripts\python.exe"
if ($Force -or -not (Test-Path $py)) {
  Write-Step "criando venv em $venv"
  & py -3 -m venv $venv
  if ($LASTEXITCODE -ne 0) { throw "falha ao criar venv" }
}
Write-Step "instalando requirements.txt"
& $py -m pip install --disable-pip-version-check -q --upgrade pip
& $py -m pip install --disable-pip-version-check -q -r (Join-Path $Root "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "pip install falhou" }
$semgrepExe = Join-Path $venv "Scripts\semgrep.exe"
$semgrepVer = (& $semgrepExe --version 2>$null | Select-Object -First 1)
Write-Step "semgrep $semgrepVer"

# ---------- 2. OSV-Scanner ----------
$osvDir = Join-Path $Tools "osv-scanner"; New-Item -ItemType Directory -Force -Path $osvDir | Out-Null
$osvExe = Join-Path $osvDir "osv-scanner.exe"
if ($Force -or -not (Test-Path $osvExe)) {
  $base = "https://github.com/google/osv-scanner/releases/download/$OsvVersion"
  $tmp  = Join-Path $osvDir "osv-scanner_windows_amd64.exe"
  $sums = Join-Path $osvDir "SHA256SUMS"
  Invoke-Download "$base/osv-scanner_windows_amd64.exe" $tmp
  Invoke-Download "$base/osv-scanner_SHA256SUMS" $sums
  $expected = (Get-Content $sums | Where-Object { $_ -match "osv-scanner_windows_amd64\.exe$" } | Select-Object -First 1).Split(" ")[0].ToLower()
  $actual = Get-FileSha256 $tmp
  if (-not $expected -or $expected -ne $actual) { Remove-Item $tmp -Force; throw "SHA256 do osv-scanner não confere ($actual vs $expected)" }
  Move-Item -Force $tmp $osvExe
  Write-Step "osv-scanner verificado (sha256 $actual)"
}
$osvVer = (& $osvExe --version 2>$null | Select-Object -First 1)

# ---------- 3. CodeQL bundle ----------
$cqDir = Join-Path $Tools "codeql"
$cqExe = Join-Path $cqDir "codeql.exe"
$cqVer = "not-installed"
if (-not $SkipCodeQL) {
  if ($Force -or -not (Test-Path $cqExe)) {
    $freeGB = (Get-PSDrive ($Tools.Substring(0,1))).Free / 1GB
    if ($freeGB -lt $MinFreeGBForCodeQL) {
      Write-Warning ("Espaço livre {0:N1} GB < {1} GB — CodeQL NÃO instalado. Libere espaço e rode de novo." -f $freeGB, $MinFreeGBForCodeQL)
    } else {
      $base = "https://github.com/github/codeql-action/releases/download/$CodeQLBundle"
      $arc  = Join-Path $Tools "codeql-bundle-win64.tar.gz"
      $chk  = Join-Path $Tools "codeql-bundle-win64.tar.gz.checksum.txt"
      Invoke-Download "$base/codeql-bundle-win64.tar.gz.checksum.txt" $chk
      Invoke-Download "$base/codeql-bundle-win64.tar.gz" $arc
      $expected = ((Get-Content $chk -Raw).Trim() -split "\s+")[0].ToLower()
      $actual = Get-FileSha256 $arc
      if ($expected -ne $actual) { Remove-Item $arc -Force; throw "SHA256 do CodeQL não confere ($actual vs $expected)" }
      Write-Step "CodeQL verificado (sha256 $actual); extraindo"
      & tar.exe -xzf $arc -C $Tools
      if ($LASTEXITCODE -ne 0) { throw "falha ao extrair CodeQL" }
      Remove-Item $arc, $chk -Force
    }
  }
  if (Test-Path $cqExe) { $cqVer = (& $cqExe version --format=terse 2>$null | Select-Object -First 1) }
}

# ---------- 4. ZAP (somente detecção) ----------
$zap = "not-installed (requer Docker ou Java 17+; ver README)"
if (Get-Command docker -ErrorAction SilentlyContinue) { $zap = "docker: ghcr.io/zaproxy/zaproxy:stable" }

# ---------- 5. tools-registry.yaml ----------
$reg = @"
# Gerado por install-tools.ps1 em $(Get-Date -Format s). Não editar à mão.
tools_root: '$Tools'
python_venv: '$venv'
python: '$py'
semgrep:
  path: '$semgrepExe'
  version: '$semgrepVer'
pip_audit:
  path: '$(Join-Path $venv "Scripts\pip-audit.exe")'
pytest:
  path: '$(Join-Path $venv "Scripts\pytest.exe")'
osv_scanner:
  path: '$osvExe'
  version: '$osvVer'
codeql:
  path: '$cqExe'
  version: '$cqVer'
zap:
  status: '$zap'
"@
$regPath = Join-Path $Root "manifests\tools-registry.yaml"
[IO.File]::WriteAllText($regPath, $reg, (New-Object Text.UTF8Encoding $false))
Write-Step "registro gravado em $regPath"
Write-Step "concluído"
