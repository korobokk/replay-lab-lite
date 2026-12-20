param([switch]$Demo,[switch]$Rotate)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
Set-Location (Split-Path $PSScriptRoot)
if (!(Test-Path .tools)) {New-Item .tools -ItemType Directory | Out-Null}
if (!(Test-Path .tools/k3d.exe)) {
    Invoke-WebRequest 'https://github.com/k3d-io/k3d/releases/download/v5.8.3/k3d-windows-amd64.exe' -OutFile .tools/k3d.exe
}
if ((Get-FileHash .tools/k3d.exe).Hash -ne '655d2aadcb1f0a0dd196c5cbc564687ba945a9547c8e82c9fc532051fb260e22') {throw 'k3d hash mismatch'}
if (!(Test-Path .venv/Scripts/python.exe)) {python -m venv .venv}
.venv/Scripts/python -m pip install -q -r backend/requirements.txt cryptography pyyaml websockets==17.4 pytest
docker info --format '{{.ServerVersion}}'
$clusters = .tools/k3d cluster list -o json | ConvertFrom-Json
if ('lite' -notin $clusters.name) {
    .tools/k3d cluster create lite --image rancher/k3s:v1.32.5-k3s1 --api-port 127.0.0.1:16553 -p '127.0.0.1:8443:30443@server:0' --k3s-arg '--disable=traefik,servicelb,metrics-server@server:0' --kubeconfig-update-default=false --kubeconfig-switch-context=false --wait
    .tools/k3d kubeconfig write lite -o .tools/kube
} elseif (!(Test-Path .tools/kube)) {
    throw 'Existing cluster lite with unknown owner. Do not reuse.'
} elseif (!(($clusters | Where-Object name -eq 'lite').serversRunning)) {
    .tools/k3d cluster start lite
}
$kc = @('--kubeconfig','.tools/kube','--context','k3d-lite','-n','lite')
kubectl @kc wait --for=condition=Ready node --all --timeout=90s
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend build
docker build --provenance=false -f backend/Dockerfile -t lite-api:1 .
docker build --provenance=false -f frontend/Dockerfile -t lite-web:1 .
.tools/k3d image import -c lite lite-api:1 lite-web:1
$knownImages = docker exec k3d-lite-server-0 crictl images -o json | ConvertFrom-Json
foreach ($tag in 'docker.io/prom/alertmanager:v0.28.1','docker.io/library/nginx:alpine') {
    if ($tag -notin $knownImages.images.repoTags) {
        docker exec k3d-lite-server-0 crictl pull $tag
    }
}
.venv/Scripts/python scripts/deploy.py --base
kubectl @kc rollout status statefulset/mq --timeout=240s
kubectl @kc rollout status statefulset/primary --timeout=180s
$flags=@()
if ($Demo) { $flags+='--demo' }
if ($Rotate) { $flags+='--rotate' }
.venv/Scripts/python scripts/deploy.py @flags
kubectl @kc rollout restart deployment/api1 deployment/api2 deployment/worker deployment/hello
foreach($name in 'api1','api2','web','balance','worker','edge','market','prom','grafana','logs','alertmanager','notifications') {
 kubectl @kc rollout status deployment/$name --timeout=150s
}
Write-Host 'https://localhost:8443 · Run monitor/receiver.py on the analysis PC'
