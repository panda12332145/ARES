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
  [switch]$SkipZap,
  [switch]$Force,
  [string]$ZapVersion = "2.17.0",
  [string]$ZapSha256 = "94c8f767b1c2e94f0db66b3ae56514d5e3f5a728ee1b6c798e0c8fe2d61fbff0",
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
}
if (Test-Path $cqExe) { $cqVer = (& $cqExe version --format=terse 2>$null | Select-Object -First 1) }

# ---------- 4. OWASP ZAP (pacote Crossplatform + Java 17+) ----------
function Get-JavaMajor($exe) {
  # run java directly (no shell): PowerShell 5.1 mangles quoted paths passed through cmd /c
  $psi = New-Object System.Diagnostics.ProcessStartInfo
  $psi.FileName = $exe; $psi.Arguments = "-version"; $psi.UseShellExecute = $false; $psi.CreateNoWindow = $true
  $psi.RedirectStandardError = $true; $psi.RedirectStandardOutput = $true
  try { $proc = [System.Diagnostics.Process]::Start($psi) } catch { return 0 }
  $out = $proc.StandardError.ReadToEnd() + $proc.StandardOutput.ReadToEnd(); $proc.WaitForExit()
  if ($out -match 'version "(\d+)(\.(\d+))?') { if ($Matches[1] -eq "1") { return [int]$Matches[3] } else { return [int]$Matches[1] } }
  return 0
}
function Find-Java17 {
  $cands = @()
  if ($env:ARES_JAVA) { $cands += $env:ARES_JAVA }
  if ($env:JAVA_HOME) { $cands += (Join-Path $env:JAVA_HOME "bin\java.exe") }
  foreach ($base in "C:\Program Files\Java", "C:\Program Files\Eclipse Adoptium", "C:\Program Files\Microsoft", "C:\Program Files\Zulu", "C:\Program Files\Amazon Corretto") {
    if (Test-Path $base) { Get-ChildItem $base -Directory | Sort-Object Name -Descending | ForEach-Object { $cands += (Join-Path $_.FullName "bin\java.exe") } }
  }
  (Get-Command java -All -ErrorAction SilentlyContinue) | ForEach-Object { $cands += $_.Source }
  foreach ($c in $cands) { if ((Test-Path $c) -and ((Get-JavaMajor $c) -ge 17)) { return $c } }
  return $null
}
$zapDir = Join-Path $Tools "zap"
$zapJar = Join-Path $zapDir "zap-$ZapVersion.jar"
$java = Find-Java17
$zap = "not-installed"
if (-not $SkipZap) {
  if (-not $java) {
    Write-Warning "Java 17+ não encontrado — ZAP não instalado. Instale um JDK 17+ ou defina ARES_JAVA."
  } elseif ($Force -or -not (Test-Path $zapJar)) {
    $zip = Join-Path $Tools "ZAP_${ZapVersion}_Crossplatform.zip"
    Invoke-Download "https://github.com/zaproxy/zaproxy/releases/download/v$ZapVersion/ZAP_${ZapVersion}_Crossplatform.zip" $zip
    $actual = Get-FileSha256 $zip
    if ($actual -ne $ZapSha256.ToLower()) { Remove-Item $zip -Force; throw "SHA256 do ZAP não confere ($actual vs $ZapSha256)" }
    Write-Step "ZAP verificado (sha256 $actual); extraindo"
    $tmp = Join-Path $Tools "zap-extract"
    New-Item -ItemType Directory -Force -Path $tmp | Out-Null
    & tar.exe -xf $zip -C $tmp
    if ($LASTEXITCODE -ne 0) { throw "falha ao extrair ZAP" }
    if (Test-Path $zapDir) { Remove-Item $zapDir -Recurse -Force }
    Move-Item (Get-ChildItem $tmp -Directory | Select-Object -First 1).FullName $zapDir
    Remove-Item $tmp -Recurse -Force; Remove-Item $zip -Force
  }
  if ($java -and (Test-Path $zapJar)) { $zap = "installed" }
}
if ($zap -ne "installed" -and (Get-Command docker -ErrorAction SilentlyContinue)) { $zap = "docker: ghcr.io/zaproxy/zaproxy:stable" }
Write-Step "ZAP: $zap (java: $java)"

# ---------- 4b. Ferramentas de rede/ofensivas (detectadas; testes ativos só contra targets.yaml) ----------
# nmap e as demais CLIs de pentest não são baixadas automaticamente (instaladores GUI / pacotes grandes / licença):
# o script DETECTA o que já está instalado (PATH + locais comuns) e registra o caminho. Instale as que faltarem:
#   nmap:   https://nmap.org/download  (ou: winget install Insecure.Nmap)
#   ffuf/gobuster/nuclei: https://github.com/{ffuf/ffuf, OJ/gobuster, projectdiscovery/nuclei} (ou winget/go install)
#   sqlmap: https://sqlmap.org  | hashcat: https://hashcat.net  | wireshark(tshark): https://www.wireshark.org
#   metasploit(msfconsole): https://www.metasploit.com  | BloodHound: https://github.com/SpecterOps/BloodHound
#   Nessus: https://www.tenable.com/products/nessus  (comercial; licença própria)
function Find-Tool($names, $extraDirs) {
  foreach ($n in $names) {
    $c = Get-Command $n -ErrorAction SilentlyContinue
    if ($c) { return $c.Source }
  }
  foreach ($d in $extraDirs) { if (Test-Path $d) { return $d } }
  return ""
}
$nmap = Find-Tool @("nmap.exe", "nmap") @("C:\Program Files (x86)\Nmap\nmap.exe", "C:\Program Files\Nmap\nmap.exe")
if ($nmap) { Write-Step "nmap: $nmap" } else { Write-Warning "nmap não encontrado — instale (https://nmap.org/download) para a auditoria de cybersec (run-nmap.py)." }
$optMap = [ordered]@{
  ffuf     = (Find-Tool @("ffuf.exe", "ffuf") @())
  gobuster = (Find-Tool @("gobuster.exe", "gobuster") @())
  nuclei   = (Find-Tool @("nuclei.exe", "nuclei") @())
  sqlmap   = (Find-Tool @("sqlmap.exe", "sqlmap", "sqlmap.py") @())
  hashcat  = (Find-Tool @("hashcat.exe", "hashcat") @("C:\hashcat\hashcat.exe"))
  tshark   = (Find-Tool @("tshark.exe", "tshark") @("C:\Program Files\Wireshark\tshark.exe"))
  msfconsole = (Find-Tool @("msfconsole.bat", "msfconsole") @("C:\metasploit-framework\bin\msfconsole.bat"))
  bloodhound = (Find-Tool @("bloodhound.exe", "SharpHound.exe", "bloodhound-python") @())
  nessus   = (Find-Tool @("nessuscli.exe", "nessuscli") @("C:\Program Files\Tenable\Nessus\nessuscli.exe"))
}
$optLines = ($optMap.GetEnumerator() | ForEach-Object { "  $($_.Key): '$($_.Value)'" }) -join "`n"
$found = ($optMap.GetEnumerator() | Where-Object { $_.Value } | ForEach-Object { $_.Key }) -join ", "
Write-Step "ferramentas ofensivas detectadas: $(if ($found) { $found } else { 'nenhuma (instale conforme o cabeçalho da seção 4b)' })"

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
  path: '$zapJar'
  version: '$ZapVersion'
  java: '$java'
  home: '$(Join-Path $Tools "zap-home")'
nmap:
  path: '$nmap'
# Ferramentas ofensivas detectadas (usadas só no modo audit-cybersec, contra manifests/targets.yaml).
# Caminho vazio = não instalada; as skills ofensivas caem para guia manual. Burp é via MCP (servidor 'burp').
offensive_tools:
$optLines
"@
$regPath = Join-Path $Root "manifests\tools-registry.yaml"
[IO.File]::WriteAllText($regPath, $reg, (New-Object Text.UTF8Encoding $false))
Write-Step "registro gravado em $regPath"
Write-Step "concluído"
