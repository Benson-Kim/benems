<#
.SYNOPSIS
    Runs every BeneMS check from the repository root. CI runs this same script.

.EXAMPLE
    .\verify.ps1
    .\verify.ps1 -Only ruff,pytest
    .\verify.ps1 -Skip semgrep,pnpm-audit
    .\verify.ps1 -Install
    .\verify.ps1 -Only semgrep -RegistryRules
    .\verify.ps1 -Only pytest -TestPart 2/5
#>
[CmdletBinding()]
param(
    [string[]]$Only = @(),
    [string[]]$Skip = @(),
    [switch]$Install,
    [switch]$RegistryRules,
    [string]$TestPart = '',
    [string]$ContractBase = $env:CONTRACT_BASE
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$Root = $PSScriptRoot
$Api = Join-Path $Root 'api'
$Ui = Join-Path $Root 'ui'
$Reports = Join-Path $Root '.verify'
$SemgrepProject = Join-Path $Root 'tools/semgrep'
# Fetched live and changing without a commit, so only -RegistryRules runs them, never CI.
$SemgrepRegistryRules = @('p/python', 'p/django', 'p/typescript', 'p/react')

function Invoke-Tool {
    param(
        [Parameter(Mandatory)][string]$Directory,
        [Parameter(Mandatory)][string]$Command,
        [string[]]$Arguments = @()
    )
    Write-Host "> $Command $($Arguments -join ' ')" -ForegroundColor DarkGray
    # Cleared so that a command that never starts cannot pass on the previous one's exit code. $? cannot
    # tell the two apart: Windows PowerShell sets it to false whenever a tool writes to stderr.
    $global:LASTEXITCODE = $null
    $ErrorActionPreference = 'Continue'
    Push-Location $Directory
    try {
        & $Command @Arguments 2>&1 | ForEach-Object { "$_" } | Out-Host
        if ($null -eq $LASTEXITCODE) { throw "$Command could not be started" }
        if ($LASTEXITCODE -ne 0) {
            $firstArg = if ($Arguments.Count -gt 0) { " $($Arguments[0])" } else { '' }
            throw "$Command$firstArg exited with code $LASTEXITCODE"
        }
    }
    finally {
        Pop-Location
    }
}

function Invoke-Uv {
    param([Parameter(Mandatory)][string]$Directory, [string[]]$Arguments = @())
    Invoke-Tool -Directory $Directory -Command 'uv' -Arguments $Arguments
}

function Invoke-Pnpm {
    param([string[]]$Arguments = @())
    Invoke-Tool -Directory $Ui -Command 'pnpm' -Arguments $Arguments
}

function Assert-Tool {
    param([string]$Name, [string]$Hint)
    if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) { throw "$Name is not installed. $Hint" }
}

function Use-Environment {
    param([hashtable]$Values, [scriptblock]$Script)
    $saved = @{}
    foreach ($name in $Values.Keys) {
        $saved[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
        [Environment]::SetEnvironmentVariable($name, $Values[$name], 'Process')
    }
    try { & $Script }
    finally {
        foreach ($name in $saved.Keys) {
            # PowerShell 7 passes $null to SetEnvironmentVariable as '', which leaves the variable set but empty.
            if ($null -eq $saved[$name]) { Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue }
            else { [Environment]::SetEnvironmentVariable($name, $saved[$name], 'Process') }
        }
    }
}

function New-ThrowawayKey {
    $bytes = New-Object byte[] 48
    $random = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $random.GetBytes($bytes) } finally { $random.Dispose() }
    [Convert]::ToBase64String($bytes)
}

function New-ThrowawayFernetKey {
    # cryptography's Fernet needs exactly 32 random bytes in URL-safe Base64 (padding kept).
    $bytes = New-Object byte[] 32
    $random = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $random.GetBytes($bytes) } finally { $random.Dispose() }
    [Convert]::ToBase64String($bytes).Replace('+', '-').Replace('/', '_')
}

function Get-SemgrepEnvironment {
    $environment = @{ PYTHONUTF8 = '1' }
    # On Windows uv cannot remove semgrep's pywin32 .data folder from its cache under AppData (os error 32).
    if ([Environment]::OSVersion.Platform -eq 'Win32NT' -and -not $env:UV_CACHE_DIR) {
        $environment['UV_CACHE_DIR'] = Join-Path $Reports 'uv-cache'
    }
    $environment
}

function Test-GitRef {
    param([string]$Ref)
    $global:LASTEXITCODE = $null
    $ErrorActionPreference = 'Continue'
    & git -C $Root rev-parse --verify --quiet "$Ref^{commit}" > $null 2> $null
    return ($LASTEXITCODE -eq 0)
}

function Get-ContractBase {
    if ($ContractBase -and $ContractBase -notmatch '^0+$' -and (Test-GitRef $ContractBase)) { return $ContractBase }
    if ($env:GITHUB_BASE_REF -and (Test-GitRef "origin/$($env:GITHUB_BASE_REF)")) { return "origin/$($env:GITHUB_BASE_REF)" }
    if (Test-GitRef 'origin/main') { return 'origin/main' }
    return ''
}

$DeploySettings = @{
    DJANGO_SETTINGS_MODULE       = 'config.settings.production'
    ENVIRONMENT_NAME             = 'verify'
    ALLOWED_HOSTS                = 'app.invalid'
    CSRF_TRUSTED_ORIGINS         = 'https://app.invalid'
    AWS_REGION                   = 'af-south-1'
    QUARANTINE_BUCKET            = 'verify'
    CLEAN_BUCKET                 = 'verify'
    EXPORTS_BUCKET               = 'verify'
    E2EE_BUCKET                  = 'verify'
    SAFEGUARDING_EVIDENCE_BUCKET = 'verify'
    DOCUMENTS_KMS_KEY_ID         = 'verify'
    SAFEGUARDING_KMS_KEY_ID      = 'verify'
    SES_FROM_ADDRESS             = 'noreply@app.invalid'
    DATABASE_URL                 = 'postgres://db.invalid:5432/benems'
    TRUSTED_PROXY_COUNT          = '1'
    RESTORE_CONTROL_BUCKET       = 'verify'
    DATABASE_CA_BUNDLE           = '/etc/ssl/certs/database-ca.pem'
}

$Checks = [ordered]@{
    'ruff'      = {
        Invoke-Uv $Root @('run', '--project', 'api', '--locked', 'ruff', 'check', '.')
        Invoke-Uv $Root @('run', '--project', 'api', '--locked', 'ruff', 'format', '--check', '.')
    }
    'mypy'      = { Invoke-Uv $Api @('run', '--locked', 'mypy') }
    'settings'  = {
        $deploy = $DeploySettings.Clone()
        $deploy['BENEMS_SECRET_KEY'] = New-ThrowawayKey
        $deploy['MFA_ENCRYPTION_KEY'] = New-ThrowawayFernetKey
        $deploy['OUTBOX_ENCRYPTION_KEY'] = New-ThrowawayFernetKey
        $deploy['SOURCE_KEY_DIGEST_KEY'] = New-ThrowawayFernetKey
        $deploy['CHAT_FRANKING_KEYS'] = "1:$((New-ThrowawayFernetKey).Replace('-', '+').Replace('_', '/'))"
        Use-Environment $deploy {
            Invoke-Uv $Api @('run', '--locked', 'python', 'manage.py', 'check', '--deploy', '--fail-level', 'WARNING')
        }
        Use-Environment @{ DJANGO_SETTINGS_MODULE = 'config.settings.test' } {
            Invoke-Uv $Api @('run', '--locked', 'python', 'manage.py', 'makemigrations', '--check', '--dry-run')
        }
    }
    'pytest'    = {
        $arguments = @('run', '--locked', 'pytest')
        if ($TestPart) { $arguments += @('--part', $TestPart) }
        Invoke-Uv $Api $arguments
    }
    'tsc'       = { Invoke-Pnpm @('run', '--silent', 'typecheck') }
    'eslint'    = { Invoke-Pnpm @('run', '--silent', 'lint') }
    'vitest'    = { Invoke-Pnpm @('run', '--silent', 'test') }
    'build'     = { Invoke-Pnpm @('run', '--silent', 'build') }
    'browser'   = {
        if (-not $env:DATABASE_URL) { throw 'SKIP: set DATABASE_URL to run the tests that drive real browsers' }
        Invoke-Pnpm @('run', '--silent', 'test:browser')
    }
    'gitleaks'  = {
        Assert-Tool 'gitleaks' 'Install it with: winget install Gitleaks.Gitleaks'
        $common = @('--config', '.gitleaks.toml', '--redact', '--no-banner', '--verbose')
        Invoke-Tool $Root 'gitleaks' (@('dir', '.') + $common)
        # HEAD only: CI fetches every branch, and another branch's findings are that branch's to fix.
        if (Test-GitRef 'HEAD') { Invoke-Tool $Root 'gitleaks' (@('git', '.', '--log-opts=HEAD') + $common) }
    }
    'semgrep'   = {
        # Semgrep and its dependencies come from tools/semgrep/uv.lock, pinned with hashes.
        $semgrep = @('run', '--project', $SemgrepProject, '--locked', '--python', '3.13', 'semgrep')
        $ruleTests = $semgrep + @('--test', '--metrics', 'off', '--config', '.semgrep/benems.yml')
        $arguments = $semgrep + @('scan', '--error', '--metrics', 'off', '--quiet')
        $configs = @('.semgrep') + $(if ($RegistryRules) { $SemgrepRegistryRules } else { @() })
        $arguments += $configs | ForEach-Object { '--config', $_ }
        Use-Environment (Get-SemgrepEnvironment) {
            foreach ($samples in 'py', 'tsx', 'jsx') { Invoke-Uv $Root ($ruleTests + ".semgrep/benems.$samples") }
            Invoke-Uv $Root $arguments
        }
    }
    'pip-audit' = {
        # Pillow has no fixed release for this one yet. It affects only PIL.ImageMath, which evaluates expressions
        # and which nothing here imports. Remove it as soon as a fixed release is out; from the date below the
        # check fails until someone has looked again.
        $unfixed = @('GHSA-rr9w-vmjp-9cg9')
        if ((Get-Date) -ge [datetime]'2027-01-31') { $unfixed = @() }
        $ignored = @($unfixed | ForEach-Object { '--ignore-vuln'; $_ })
        foreach ($project in 'api', 'tools/semgrep') {
            $requirements = Join-Path $Reports "requirements-$($project -replace '/', '-').txt"
            Invoke-Uv $Root @('export', '--project', $project, '--locked', '--all-groups', '--no-emit-project', '--quiet',
                '--format', 'requirements-txt', '--output-file', $requirements)
            Invoke-Uv $Root (@('run', '--project', 'api', '--locked', 'pip-audit', '--requirement', $requirements,
                '--require-hashes', '--disable-pip', '--progress-spinner', 'off') + $ignored)
        }
    }
    'pnpm-audit' = { Invoke-Pnpm @('audit', '--audit-level', 'moderate') }
    'contracts' = {
        Invoke-Uv $Root @('run', '--project', 'api', '--locked', 'pytest', 'scripts', '-q', '-p', 'no:cacheprovider')
        $arguments = @('run', '--project', 'api', '--locked', 'python', 'scripts/check_contracts.py')
        $base = Get-ContractBase
        if ($base) { $arguments += @('--base', $base) }
        Invoke-Uv $Root $arguments
    }
}

$Only = @($Only | ForEach-Object { $_ -split ',' } | Where-Object { $_ })
$Skip = @($Skip | ForEach-Object { $_ -split ',' } | Where-Object { $_ })
$unknown = @($Only + $Skip | Where-Object { -not $Checks.Contains($_) })
if ($unknown.Count) { throw "Unknown check(s): $($unknown -join ', '). Known: $($Checks.Keys -join ', ')" }

New-Item -ItemType Directory -Force -Path $Reports | Out-Null

if ($Install) {
    Write-Host "`n== install" -ForegroundColor Cyan
    Invoke-Uv $Api @('sync', '--locked')
    Use-Environment (Get-SemgrepEnvironment) { Invoke-Uv $SemgrepProject @('sync', '--locked') }
    Invoke-Pnpm @('install', '--frozen-lockfile')
    Invoke-Pnpm @('exec', 'playwright', 'install', 'chromium')
}

$results = New-Object System.Collections.Generic.List[object]
foreach ($name in $Checks.Keys) {
    if ($Skip -contains $name -or ($Only.Count -and $Only -notcontains $name)) {
        $results.Add([pscustomobject]@{ Check = $name; Result = 'SKIP'; Seconds = 0; Detail = 'not selected' })
        continue
    }
    Write-Host "`n== $name" -ForegroundColor Cyan
    $watch = [Diagnostics.Stopwatch]::StartNew()
    $result = 'PASS'
    $detail = ''
    try { & $Checks[$name] | Out-Host }
    catch {
        $detail = $_.Exception.Message
        $result = if ($detail.StartsWith('SKIP: ')) { 'SKIP' } else { 'FAIL' }
        $detail = $detail -replace '^SKIP: ', ''
        Write-Host "$result ${name}: $detail" -ForegroundColor $(if ($result -eq 'SKIP') { 'Yellow' } else { 'Red' })
    }
    $seconds = [math]::Round($watch.Elapsed.TotalSeconds, 1)
    $results.Add([pscustomobject]@{ Check = $name; Result = $result; Seconds = $seconds; Detail = $detail })
}

Write-Host "`n== summary" -ForegroundColor Cyan
$results | Format-Table -AutoSize -Wrap | Out-String -Width 200 | Write-Host

if ($env:GITHUB_STEP_SUMMARY) {
    $rows = $results | ForEach-Object {
        $cleanDetail = ($_.Detail -replace '[\r\n]+', ' ') -replace '\|', '\|'
        "| $($_.Check) | $($_.Result) | $($_.Seconds) | $cleanDetail |"
    }
    @('| Check | Result | Seconds | Detail |', '| --- | --- | --- | --- |') + $rows |
        Add-Content -Path $env:GITHUB_STEP_SUMMARY -Encoding utf8
}

$failed = @($results | Where-Object { $_.Result -eq 'FAIL' })
if ($failed.Count) {
    Write-Host "$($failed.Count) check(s) failed: $(($failed | ForEach-Object { $_.Check }) -join ', ')" -ForegroundColor Red
    exit 1
}
Write-Host 'All selected checks passed.' -ForegroundColor Green
