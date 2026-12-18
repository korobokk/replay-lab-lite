$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot)
if (!(Test-Path .tools/kube)) {throw 'Missing isolated kubeconfig'}
.tools/k3d cluster stop lite
