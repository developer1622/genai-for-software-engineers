$ErrorActionPreference = 'Stop'

if ([string]::IsNullOrWhiteSpace($env:USERPROFILE)) {
    throw 'USERPROFILE is not set. Run this script from a normal Windows PowerShell session.'
}

$nodeCommand = Get-Command 'node.exe' -ErrorAction SilentlyContinue
$npxCommand = Get-Command 'npx.cmd' -ErrorAction SilentlyContinue
if (-not $nodeCommand) {
    throw 'Windows node.exe was not found. Install the Windows Node.js distribution from https://nodejs.org/ and reopen PowerShell.'
}
if (-not $npxCommand) {
    throw "Found node.exe at $($nodeCommand.Source), but npx.cmd is missing. This is likely a bundled Node runtime without npm. Install the full Windows Node.js distribution (including npm/npx) from https://nodejs.org/; a per-user ZIP install works without administrator rights."
}

$nodeVersionText = (& $nodeCommand.Source --version 2>$null).Trim()
if ($LASTEXITCODE -ne 0 -or $nodeVersionText -notmatch '^v(?<major>\d+)\.') {
    throw "Could not read the Node.js version. Command output: $nodeVersionText"
}
if ([int]$Matches['major'] -lt 18) {
    throw "Node.js 18 or newer is required. Found $nodeVersionText."
}

$configDir = Join-Path $env:USERPROFILE '.gemini\config'
$configPath = Join-Path $configDir 'mcp_config.json'
New-Item -ItemType Directory -Path $configDir -Force | Out-Null

if (Test-Path -LiteralPath $configPath) {
    try {
        $config = Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
    } catch {
        throw "Existing MCP config is not valid JSON; it was left unchanged: $configPath`n$($_.Exception.Message)"
    }

    if ($null -eq $config -or $config -isnot [pscustomobject]) {
        throw "Existing MCP config must contain a JSON object; it was left unchanged: $configPath"
    }

    $backupPath = "$configPath.bak-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
    Copy-Item -LiteralPath $configPath -Destination $backupPath
} else {
    $config = [pscustomobject]@{
        mcpServers = [pscustomobject]@{}
    }
}

$serversProperty = $config.PSObject.Properties['mcpServers']
if (-not $serversProperty) {
    $config | Add-Member -MemberType NoteProperty -Name 'mcpServers' -Value ([pscustomobject]@{})
} elseif ($null -eq $config.mcpServers) {
    $config.mcpServers = [pscustomobject]@{}
} elseif ($config.mcpServers -isnot [pscustomobject]) {
    throw "The mcpServers setting must be a JSON object; config was not changed: $configPath"
}

$serverEntry = [pscustomobject]@{
    command = 'cmd.exe'
    args = @('/c', 'npx', '-y', '@ajsmonty/adobe-mcp@1.5.2')
    env = [pscustomobject]@{
        ADOBE_MCP_APPS = 'all'
    }
}

$config.mcpServers | Add-Member -MemberType NoteProperty -Name 'adobe-mcp' -Value $serverEntry -Force

$json = $config | ConvertTo-Json -Depth 100
$utf8NoBom = New-Object System.Text.UTF8Encoding -ArgumentList $false
[System.IO.File]::WriteAllText($configPath, $json + [Environment]::NewLine, $utf8NoBom)

try {
    $verified = Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
    if ($verified.mcpServers.'adobe-mcp'.env.ADOBE_MCP_APPS -ne 'all') {
        throw 'Adobe MCP config entry did not validate.'
    }
} catch {
    throw "Config was written but validation failed: $configPath`n$($_.Exception.Message)"
}

Write-Host "Adobe MCP configured for all app toolsets: $configPath"
if ($backupPath) {
    Write-Host "Previous config backed up to: $backupPath"
}
Write-Host 'No administrator permissions were needed.'
Write-Host 'Restart Antigravity CLI, run /mcp, and restart or enable adobe-mcp.'
