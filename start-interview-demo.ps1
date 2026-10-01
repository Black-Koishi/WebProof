param([ValidateSet('start','stop','status')][string]$Action = 'start')
$ErrorActionPreference = 'Stop'
$DemoRoot = Join-Path $PSScriptRoot 'temp\local-demo'
$StatePath = Join-Path $DemoRoot 'supervisor.json'
if ($Action -eq 'stop') {
    New-Item -ItemType File -Path (Join-Path $DemoRoot 'stop.request') -Force | Out-Null
    Write-Host 'Stop requested. Public access requires this local demo to remain running.'
    exit
}
if ($Action -eq 'status') {
    if (Test-Path $StatePath) { Get-Content $StatePath } else { Write-Host 'Not running.' }
    exit
}
if (Test-Path $StatePath) {
    $state = Get-Content $StatePath -Raw | ConvertFrom-Json
    $now = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    if (($now - $state.updated_at) -lt 10) { Write-Host 'Interview demo is already running.'; exit }
}
foreach ($file in @('webproof\web_test_agent.db','zhicai\backend\data\procurement.db','mailpit.exe')) {
    if (-not (Test-Path (Join-Path $DemoRoot $file))) { throw "Missing migration file: $file" }
}
foreach ($DemoPort in @(1025,8025,18010,18011,18012)) {
    $Probe = New-Object System.Net.Sockets.TcpClient
    try {
        $Probe.Connect('127.0.0.1', $DemoPort)
        throw "Port $DemoPort is already occupied. Do not forward an unknown local service."
    } catch [System.Net.Sockets.SocketException] {
        # Connection refused means this port is available.
    } finally { $Probe.Dispose() }
}
$Script = Join-Path $PSScriptRoot 'deploy\interview\local-supervisor.py'
Start-Process -FilePath (Join-Path $PSScriptRoot '.venv\Scripts\python.exe') -ArgumentList @('"' + $Script + '"') -WorkingDirectory $DemoRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $DemoRoot 'supervisor.stdout.log') -RedirectStandardError (Join-Path $DemoRoot 'supervisor.stderr.log') | Out-Null
Write-Host 'Interview demo starting. Use -Action status to inspect. Logs: temp\local-demo'
