param([switch]$Stop,[switch]$AcceptSplunkTerms,[switch]$PortsOnly,[switch]$Rebuild)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
Set-Location (Split-Path $PSScriptRoot)
$root = (Get-Location).Path
$kc = @('--kubeconfig','.tools/kube','--context','k3d-lite','-n','lite')
if ($env:DOCKER_HOST -or (docker context inspect --format '{{.Endpoints.docker.Host}}') -notlike 'npipe://*') { throw 'Local Docker Desktop required' }
function Background($name,$file,$arguments,$port) {
    $idfile = ".local/$name.pid"
    if (Test-Path $idfile) {
        $info = Get-Content $idfile -Raw | ConvertFrom-Json
        $proc = Get-Process -Id $info.id -ErrorAction SilentlyContinue
        if ($proc -and $proc.StartTime.ToUniversalTime().Ticks.ToString() -eq $info.start) {
            if ($Stop) {
                if ($name -eq 'receiver') {
                    Get-CimInstance Win32_Process -Filter "ParentProcessId=$($proc.Id)" |
                       Where-Object { $_.Name -eq 'python.exe' -and $_.CommandLine -match 'monitor/receiver.py' } |
                       ForEach-Object { Stop-Process -Id $_.ProcessId }
                }
                if (!$proc.HasExited) { Stop-Process -InputObject $proc }
            }
            return
        }
    }
    if ($Stop) { return }
    if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) { throw "Local port $port already occupied" }
    $proc = Start-Process -FilePath $file -ArgumentList $arguments -WorkingDirectory $root -WindowStyle Hidden -PassThru -RedirectStandardError ".local/$name.err" -RedirectStandardOutput ".local/$name.out"
    @{id=$proc.Id;start=$proc.StartTime.ToUniversalTime().Ticks.ToString()} | ConvertTo-Json | Set-Content $idfile
}
if (!$Stop -and !$PortsOnly) {
    if ($Rebuild -or !(Test-Path .tools/kube)) { & ./scripts/start.ps1 }
    else {
        $cluster = .tools/k3d cluster list -o json | ConvertFrom-Json | Where-Object name -eq 'lite'
        if (!$cluster.serversRunning) { .tools/k3d cluster start lite }
        kubectl @kc wait --for=condition=Ready node --all --timeout=90s
    }
    $opts = @()
    if ($AcceptSplunkTerms) { $opts += '--accept-splunk-terms' }
    .venv/Scripts/python monitor/analysis.py up @opts
}
if (!$Stop) {
    if (!(Test-Path .tools/kube)) {throw 'No local cluster'}
    $env:RECEIVER_BIND = '127.0.0.1'
}
Background receiver "$root\.venv\Scripts\python.exe" 'monitor/receiver.py' (Get-Content infrastructure/lab.json -Raw | ConvertFrom-Json).log_port
foreach ($item in @('prom:19090:9090','grafana:13000:3000','alertmanager:19093:9093')) {
    $n,$p,$t = $item.Split(':')
    if (!$Stop) {kubectl @kc rollout status deployment/$n --timeout=120s}
    Background "port-$n" 'kubectl' ($kc + @('port-forward','--address','127.0.0.1',"svc/$n",("{0}:{1}" -f $p,$t))) $p
}
if ($Stop -and !$PortsOnly) {
    .venv/Scripts/python monitor/analysis.py stop
    & ./scripts/stop.ps1
}
if (!$Stop) { Write-Host 'Replay https://localhost:8443 | Splunk :18000 | Kibana :15601 | Graylog :19000 | Prometheus :19090 | Grafana :13000 | Alertmanager :19093' }
