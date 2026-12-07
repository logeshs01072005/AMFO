$ErrorActionPreference = 'Stop'

function ConvertTo-PlainTextFromSecureString {
    param([System.Security.SecureString]$SecureString)

    $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($SecureString)
    try {
        return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
    } finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
    }
}

$credentialDirectory = Join-Path $env:LOCALAPPDATA 'AMFO'
$credentialPath = Join-Path $credentialDirectory 'startup-credentials.json'
$hasAdminCredentials = $false
$hasSupabaseCredentials = $false
$needsCredentialSave = $true

if (Test-Path -LiteralPath $credentialPath) {
    $savedCredentials = Get-Content -LiteralPath $credentialPath -Raw | ConvertFrom-Json
    if ($savedCredentials.Version -ge 1 -and $savedCredentials.Version -le 4) {
        $env:ADMIN_EMAIL = ConvertTo-PlainTextFromSecureString (
            ConvertTo-SecureString -String $savedCredentials.AdminEmail
        )
        $env:ADMIN_PASSWORD = ConvertTo-PlainTextFromSecureString (
            ConvertTo-SecureString -String $savedCredentials.AdminPassword
        )
        $hasAdminCredentials = $true
        Write-Host 'Loaded saved admin login. Configure Supabase for this project.'
    } elseif ($savedCredentials.Version -ge 5 -and $savedCredentials.Version -le 8) {
        $env:ADMIN_EMAIL = ConvertTo-PlainTextFromSecureString (
            ConvertTo-SecureString -String $savedCredentials.AdminEmail
        )
        $env:ADMIN_PASSWORD = ConvertTo-PlainTextFromSecureString (
            ConvertTo-SecureString -String $savedCredentials.AdminPassword
        )
        $env:SUPABASE_URL = ConvertTo-PlainTextFromSecureString (
            ConvertTo-SecureString -String $savedCredentials.SupabaseUrl
        )
        $env:SUPABASE_ANON_KEY = ConvertTo-PlainTextFromSecureString (
            ConvertTo-SecureString -String $savedCredentials.SupabaseAnonKey
        )
        $env:SUPABASE_SERVICE_ROLE_KEY = ConvertTo-PlainTextFromSecureString (
            ConvertTo-SecureString -String $savedCredentials.SupabaseServiceRoleKey
        )
        $hasAdminCredentials = $true
        $hasSupabaseCredentials = $true
        if ($savedCredentials.Version -eq 8) {
            $needsCredentialSave = $false
            Write-Host 'Loaded Supabase and admin settings from encrypted storage.'
        } else {
            Write-Host 'Loaded Supabase settings. Updating saved credential format.'
        }
    } else {
        throw "Unsupported credentials file format: $credentialPath"
    }
}

if (-not $hasAdminCredentials) {
    $env:ADMIN_EMAIL = 'admin@port.com'
    $secureAdminPassword = Read-Host 'Set admin portal password (12+ characters)' -AsSecureString
    $env:ADMIN_PASSWORD = ConvertTo-PlainTextFromSecureString $secureAdminPassword
} else {
    $secureAdminPassword = ConvertTo-SecureString -String $env:ADMIN_PASSWORD -AsPlainText -Force
}
if ($env:ADMIN_PASSWORD.Length -lt 12) {
    throw 'Admin portal password must be at least 12 characters long.'
}

if (-not $hasSupabaseCredentials) {
    $env:SUPABASE_URL = (Read-Host 'Supabase Project URL').Trim().TrimEnd('/')
    $env:SUPABASE_ANON_KEY = (Read-Host 'Supabase Publishable key').Trim()
    $secureSupabaseServiceKey = Read-Host 'Supabase Secret key (masked)' -AsSecureString
    $env:SUPABASE_SERVICE_ROLE_KEY = ConvertTo-PlainTextFromSecureString $secureSupabaseServiceKey
    if (-not $env:SUPABASE_URL -or -not $env:SUPABASE_ANON_KEY -or -not $env:SUPABASE_SERVICE_ROLE_KEY) {
        throw 'Enter the Supabase Project URL, Publishable key, and Secret key.'
    }
    if ($env:SUPABASE_URL -notmatch '^https://[^/]+\.supabase\.co$') {
        throw 'Enter the Supabase Project URL, such as https://project-ref.supabase.co.'
    }
} else {
    $secureSupabaseServiceKey = ConvertTo-SecureString -String $env:SUPABASE_SERVICE_ROLE_KEY -AsPlainText -Force
}

if ($needsCredentialSave) {
    $secureAdminEmail = ConvertTo-SecureString -String $env:ADMIN_EMAIL -AsPlainText -Force
    $secureSupabaseUrl = ConvertTo-SecureString -String $env:SUPABASE_URL -AsPlainText -Force
    $secureSupabaseAnonKey = ConvertTo-SecureString -String $env:SUPABASE_ANON_KEY -AsPlainText -Force
    $credentialValues = @{
        Version = 8
        AdminEmail = ConvertFrom-SecureString $secureAdminEmail
        AdminPassword = ConvertFrom-SecureString $secureAdminPassword
        SupabaseUrl = ConvertFrom-SecureString $secureSupabaseUrl
        SupabaseAnonKey = ConvertFrom-SecureString $secureSupabaseAnonKey
        SupabaseServiceRoleKey = ConvertFrom-SecureString $secureSupabaseServiceKey
    }

    New-Item -ItemType Directory -Path $credentialDirectory -Force | Out-Null
    $temporaryCredentialPath = "$credentialPath.tmp"
    $credentialValues | ConvertTo-Json | Set-Content -LiteralPath $temporaryCredentialPath -Encoding UTF8
    Move-Item -LiteralPath $temporaryCredentialPath -Destination $credentialPath -Force
    Write-Host 'Saved Supabase settings encrypted for this Windows account.'
}

Write-Host "Admin sign-in email: $env:ADMIN_EMAIL"
Write-Host 'Supabase authentication settings are loaded.'

$pythonExecutable = Join-Path $PSScriptRoot 'venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonExecutable)) {
    throw "Backend Python environment not found: $pythonExecutable"
}

Push-Location $PSScriptRoot
& $pythonExecutable -m uvicorn main:app --host 127.0.0.1 --port 8000
$backendExitCode = $LASTEXITCODE
Pop-Location
exit $backendExitCode
exit $LASTEXITCODE
