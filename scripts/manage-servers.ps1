# EAIP Server Manager - Start/Stop/Check all EAIP services

param(
    [ValidateSet("start", "stop", "status", "restart")]
    [string]$Action = "restart"
)

$ErrorActionPreference = "Continue"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = Split-Path -Parent $ScriptDir

# Load .env file if exists
$envFile = Join-Path $ProjectRoot ".env"
$envVars = @{}
if (Test-Path $envFile) {
    Get-Content $envFile | ForEach-Object {
        if ($_ -match '^\s*([^#][^=]+)=(.*)$') {
            $envVars[$matches[1].Trim()] = $matches[2].Trim().Trim('"').Trim("'")
        }
    }
}

# Configuration
$QdrantURL = "http://localhost:6333"
$RedisHost = "localhost"
$RedisPort = 6379
$OllamaURL = if ($envVars["OLLAMA_BASE_URL"]) { $envVars["OLLAMA_BASE_URL"] } else { "http://192.168.0.119:11434" }
$BackendURL = "http://localhost:8000/api/docs"
$FrontendURL = "http://localhost:5899"

# AI Provider Config
$AnthropicKey = if ($envVars["ANTHROPIC_API_KEY"]) { $envVars["ANTHROPIC_API_KEY"] } else { $env:ANTHROPIC_API_KEY }
$GitHubToken = if ($envVars["GITHUB_TOKEN"]) { $envVars["GITHUB_TOKEN"] } else { $env:GITHUB_TOKEN }
$GitHubModelsURL = if ($envVars["GITHUB_MODELS_BASE_URL"]) { $envVars["GITHUB_MODELS_BASE_URL"] } else { "https://models.inference.ai.azure.com" }
$CohereKey = if ($envVars["COHERE_API_KEY"]) { $envVars["COHERE_API_KEY"] } else { $env:COHERE_API_KEY }

function Write-Status {
    param([string]$Message, [string]$Status)
    $color = switch ($Status) {
        "OK" { "Green" }
        "FAIL" { "Red" }
        "WARN" { "Yellow" }
        "INFO" { "Cyan" }
        default { "White" }
    }
    Write-Host "  [$Status] $Message" -ForegroundColor $color
}

function Write-Detail {
    param([string]$Label, [string]$Value, [bool]$IsOK = $true)
    $color = if ($IsOK) { "Green" } else { "Red" }
    $symbol = if ($IsOK) { "+" } else { "-" }
    Write-Host "       $symbol $Label : " -NoNewline -ForegroundColor Gray
    Write-Host $Value -ForegroundColor $color
}

function Test-HttpService {
    param([string]$URL, [int]$Timeout = 3)
    try {
        $null = Invoke-WebRequest -Uri $URL -TimeoutSec $Timeout -UseBasicParsing
        return $true
    } catch {
        return $false
    }
}

function Test-TcpPort {
    param([string]$HostName, [int]$Port)
    try {
        $tcp = New-Object System.Net.Sockets.TcpClient($HostName, $Port)
        $tcp.Close()
        return $true
    } catch {
        return $false
    }
}

function Get-OllamaModels {
    param([string]$BaseURL)
    try {
        $response = Invoke-WebRequest -Uri "$BaseURL/api/tags" -TimeoutSec 5 -UseBasicParsing
        $data = $response.Content | ConvertFrom-Json
        return $data.models | ForEach-Object { $_.name }
    } catch {
        return @()
    }
}

function Test-AnthropicAPI {
    param([string]$ApiKey)
    if (-not $ApiKey -or $ApiKey -eq "") { return @{ Available = $false; Error = "No API key" } }
    
    try {
        $headers = @{
            "x-api-key" = $ApiKey
            "anthropic-version" = "2023-06-01"
            "content-type" = "application/json"
        }
        $body = @{
            model = "claude-haiku-4-5-20251001"
            max_tokens = 10
            messages = @(@{ role = "user"; content = "Hi" })
        } | ConvertTo-Json -Depth 5
        
        $response = Invoke-WebRequest -Uri "https://api.anthropic.com/v1/messages" -Method POST -Headers $headers -Body $body -TimeoutSec 10 -UseBasicParsing
        return @{ Available = $true; Error = $null }
    } catch {
        $errorMsg = $_.Exception.Message
        if ($errorMsg -match "credit|billing|quota") {
            return @{ Available = $false; Error = "Billing/quota issue" }
        } elseif ($errorMsg -match "401|invalid.*key|authentication") {
            return @{ Available = $false; Error = "Invalid API key" }
        } else {
            return @{ Available = $false; Error = "API error: $($errorMsg.Substring(0, [Math]::Min(50, $errorMsg.Length)))" }
        }
    }
}

function Test-GitHubModelsAPI {
    param([string]$Token, [string]$BaseURL)
    if (-not $Token -or $Token -eq "") { return @{ Available = $false; Error = "No GitHub token" } }
    
    try {
        $headers = @{
            "Authorization" = "Bearer $Token"
            "Content-Type" = "application/json"
        }
        $body = @{
            model = "gpt-4o-mini"
            messages = @(@{ role = "user"; content = "Hi" })
            max_tokens = 5
        } | ConvertTo-Json -Depth 5
        
        $response = Invoke-WebRequest -Uri "$BaseURL/chat/completions" -Method POST -Headers $headers -Body $body -TimeoutSec 10 -UseBasicParsing
        return @{ Available = $true; Error = $null }
    } catch {
        $errorMsg = $_.Exception.Message
        if ($errorMsg -match "401|403|unauthorized") {
            return @{ Available = $false; Error = "Invalid/expired token" }
        } elseif ($errorMsg -match "rate.*limit") {
            return @{ Available = $true; Error = "Rate limited (but working)" }
        } else {
            return @{ Available = $false; Error = "API error: $($errorMsg.Substring(0, [Math]::Min(50, $errorMsg.Length)))" }
        }
    }
}

function Show-AIProviderStatus {
    Write-Host "`n=== AI MODEL PROVIDERS ===" -ForegroundColor Cyan
    
    # Ollama
    Write-Host "`n  Ollama (Local/Remote):" -ForegroundColor White
    $ollamaUp = Test-HttpService "$OllamaURL/api/tags" 5
    if ($ollamaUp) {
        Write-Detail "Status" "RUNNING" $true
        Write-Detail "URL" $OllamaURL $true
        $models = Get-OllamaModels $OllamaURL
        if ($models.Count -gt 0) {
            Write-Detail "Models" ($models -join ", ") $true
        } else {
            Write-Detail "Models" "None found" $false
        }
    } else {
        Write-Detail "Status" "NOT AVAILABLE" $false
        Write-Detail "URL" "$OllamaURL (unreachable)" $false
    }
    
    # Anthropic Claude
    Write-Host "`n  Anthropic Claude:" -ForegroundColor White
    $hasAnthropicKey = ($AnthropicKey -and $AnthropicKey.Length -gt 10)
    if ($hasAnthropicKey) {
        $keyPreview = $AnthropicKey.Substring(0, 10) + "..." + $AnthropicKey.Substring($AnthropicKey.Length - 4)
        Write-Detail "API Key" $keyPreview $true
        
        $anthropicTest = Test-AnthropicAPI $AnthropicKey
        if ($anthropicTest.Available) {
            Write-Detail "Status" "AVAILABLE" $true
            Write-Detail "Models" "claude-sonnet-4-6, claude-haiku-4-5" $true
        } else {
            Write-Detail "Status" "NOT AVAILABLE ($($anthropicTest.Error))" $false
        }
    } else {
        Write-Detail "API Key" "NOT CONFIGURED" $false
        Write-Detail "Status" "NOT AVAILABLE" $false
    }
    
    # GitHub Models
    Write-Host "`n  GitHub Models:" -ForegroundColor White
    $hasGitHubToken = ($GitHubToken -and $GitHubToken.Length -gt 10)
    if ($hasGitHubToken) {
        $tokenPreview = $GitHubToken.Substring(0, 7) + "..." + $GitHubToken.Substring($GitHubToken.Length - 4)
        Write-Detail "Token" $tokenPreview $true
        Write-Detail "URL" $GitHubModelsURL $true
        
        $githubTest = Test-GitHubModelsAPI $GitHubToken $GitHubModelsURL
        if ($githubTest.Available) {
            Write-Detail "Status" "AVAILABLE" $true
            Write-Detail "Models" "gpt-4o, gpt-4o-mini, text-embedding-3-small" $true
        } else {
            Write-Detail "Status" "NOT AVAILABLE ($($githubTest.Error))" $false
        }
    } else {
        Write-Detail "Token" "NOT CONFIGURED" $false
        Write-Detail "URL" $GitHubModelsURL $true
        Write-Detail "Status" "NOT AVAILABLE" $false
    }
    
    # Cohere
    Write-Host "`n  Cohere (Embeddings/Rerank):" -ForegroundColor White
    $hasCohereKey = ($CohereKey -and $CohereKey.Length -gt 5)
    if ($hasCohereKey) {
        $keyPreview = $CohereKey.Substring(0, 5) + "..." + $CohereKey.Substring($CohereKey.Length - 4)
        Write-Detail "API Key" $keyPreview $true
        Write-Detail "Status" "CONFIGURED" $true
        Write-Detail "Models" "embed-multilingual-v3.0, rerank-v3.5" $true
    } else {
        Write-Detail "API Key" "NOT CONFIGURED" $false
        Write-Detail "Status" "NOT AVAILABLE" $false
    }
    
    # Summary
    Write-Host "`n  --- Provider Summary ---" -ForegroundColor Yellow
    $providers = @()
    if ($ollamaUp) { $providers += "Ollama" }
    if ($hasAnthropicKey) { $providers += "Claude" }
    if ($hasGitHubToken) { $providers += "GitHub" }
    if ($hasCohereKey) { $providers += "Cohere" }
    
    if ($providers.Count -gt 0) {
        Write-Host "  Available: $($providers -join ', ')" -ForegroundColor Green
    } else {
        Write-Host "  WARNING: No AI providers available!" -ForegroundColor Red
    }
}

function Stop-EAIPServers {
    Write-Host "`n=== STOPPING EAIP SERVERS ===" -ForegroundColor Cyan
    $processes = Get-Process | Where-Object { $_.ProcessName -match 'python|node|esbuild' }
    if ($processes) {
        foreach ($proc in $processes) {
            try {
                Stop-Process -Id $proc.Id -Force -ErrorAction Stop
                Write-Status "Stopped $($proc.ProcessName) (PID: $($proc.Id))" "OK"
            } catch {
                Write-Status "Failed to stop $($proc.ProcessName)" "WARN"
            }
        }
        Start-Sleep -Seconds 2
    } else {
        Write-Status "No EAIP processes were running" "INFO"
    }
}

function Start-DockerService {
    param([string]$Service)
    switch ($Service) {
        "qdrant" {
            docker start qdrant 2>$null
            if ($LASTEXITCODE -ne 0) {
                docker run -d --name qdrant -p 6333:6333 -v qdrant_data:/qdrant/storage qdrant/qdrant 2>$null
            }
        }
        "redis" {
            docker start redis 2>$null
            if ($LASTEXITCODE -ne 0) {
                docker run -d --name redis -p 6379:6379 redis:7-alpine 2>$null
            }
        }
    }
}

function Test-Dependencies {
    Write-Host "`n=== CHECKING INFRASTRUCTURE ===" -ForegroundColor Cyan
    $issues = @()
    
    # Qdrant
    if (Test-HttpService $QdrantURL) {
        Write-Status "Qdrant (localhost:6333)" "OK"
    } else {
        Write-Status "Qdrant - attempting to start..." "WARN"
        Start-DockerService "qdrant"
        Start-Sleep -Seconds 3
        if (Test-HttpService $QdrantURL) {
            Write-Status "Qdrant started successfully" "OK"
        } else {
            Write-Status "Qdrant failed to start" "FAIL"
            $issues += "Qdrant"
        }
    }
    
    # Redis
    if (Test-TcpPort $RedisHost $RedisPort) {
        Write-Status "Redis (localhost:6379)" "OK"
    } else {
        Write-Status "Redis - attempting to start..." "WARN"
        Start-DockerService "redis"
        Start-Sleep -Seconds 3
        if (Test-TcpPort $RedisHost $RedisPort) {
            Write-Status "Redis started successfully" "OK"
        } else {
            Write-Status "Redis failed to start" "FAIL"
            $issues += "Redis"
        }
    }
    
    return $issues
}

function Start-EAIPServers {
    Write-Host "`n=== STARTING EAIP SERVERS ===" -ForegroundColor Cyan
    
    # Start Backend
    Write-Status "Starting Backend..." "INFO"
    Start-Process -FilePath "py" -ArgumentList "run_eaip.py" -WorkingDirectory $ProjectRoot -WindowStyle Hidden
    Start-Sleep -Seconds 5
    
    if (Test-HttpService $BackendURL 10) {
        Write-Status "Backend running on :8000" "OK"
    } else {
        Write-Status "Backend may still be starting..." "WARN"
    }
    
    # Start Frontend
    Write-Status "Starting Frontend..." "INFO"
    $frontendPath = Join-Path $ProjectRoot "frontend"
    Start-Process -FilePath "cmd" -ArgumentList "/c cd /d `"$frontendPath`" & npm run dev" -WindowStyle Hidden
    Start-Sleep -Seconds 3
    
    if (Test-HttpService $FrontendURL 5) {
        Write-Status "Frontend running on :5899" "OK"
    } else {
        Write-Status "Frontend may still be starting..." "WARN"
    }
}

function Get-ServiceStatus {
    Write-Host "`n=== INFRASTRUCTURE STATUS ===" -ForegroundColor Cyan
    
    $upCount = 0
    
    if (Test-HttpService $QdrantURL) { Write-Status "Qdrant (Vector DB)" "OK"; $upCount++ } else { Write-Status "Qdrant (Vector DB)" "FAIL" }
    if (Test-TcpPort $RedisHost $RedisPort) { Write-Status "Redis (Cache)" "OK"; $upCount++ } else { Write-Status "Redis (Cache)" "FAIL" }
    if (Test-HttpService $BackendURL 5) { Write-Status "Backend API (:8000)" "OK"; $upCount++ } else { Write-Status "Backend API (:8000)" "FAIL" }
    if (Test-HttpService $FrontendURL 5) { Write-Status "Frontend (:5899)" "OK"; $upCount++ } else { Write-Status "Frontend (:5899)" "FAIL" }
    
    # Show AI providers
    Show-AIProviderStatus
    
    Write-Host "`n=============================================" -ForegroundColor Cyan
    Write-Host "  Infrastructure: $upCount/4 services running" -ForegroundColor White
    
    if ($upCount -ge 3) {
        Write-Host "  EAIP is ready at http://localhost:5899" -ForegroundColor Green
        return $true
    } else {
        Write-Host "  Some services failed - check logs" -ForegroundColor Red
        return $false
    }
}

# Main
Write-Host "`n=============================================" -ForegroundColor Cyan
Write-Host "     EAIP Server Manager - $($Action.ToUpper())" -ForegroundColor Cyan
Write-Host "=============================================" -ForegroundColor Cyan

switch ($Action) {
    "stop" {
        Stop-EAIPServers
        Write-Host "`n  All EAIP servers stopped." -ForegroundColor Yellow
    }
    "status" {
        Get-ServiceStatus | Out-Null
    }
    "start" {
        $issues = Test-Dependencies
        Show-AIProviderStatus
        if ($issues.Count -eq 0) {
            Start-EAIPServers
            Start-Sleep -Seconds 3
            Get-ServiceStatus | Out-Null
        } else {
            Write-Host "`n  Cannot start - missing: $($issues -join ', ')" -ForegroundColor Red
        }
    }
    "restart" {
        Stop-EAIPServers
        Start-Sleep -Seconds 2
        $issues = Test-Dependencies
        if ($issues.Count -eq 0) {
            Start-EAIPServers
            Start-Sleep -Seconds 3
            Get-ServiceStatus | Out-Null
        } else {
            Write-Host "`n  Cannot start - missing: $($issues -join ', ')" -ForegroundColor Red
        }
    }
}

Write-Host ""
