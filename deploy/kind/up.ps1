# Creates the local cluster if needed and runs AIOps on it. Safe to run again.
#   up.ps1           builds the images from this folder and installs the chart
#   up.ps1 -FromGit  installs Argo CD, which deploys the pushed main branch and keeps it in sync
param([switch]$FromGit)

$ErrorActionPreference = 'Stop'
$root = Resolve-Path "$PSScriptRoot\..\.."
$context = 'kind-aiops'
$env:BUILDX_NO_DEFAULT_ATTESTATIONS = '1'  # Keeps image IDs stable between identical builds.

function Invoke-Step([string]$Step, [scriptblock]$Command) {
    Write-Host "==> $Step"
    & $Command
    if ($LASTEXITCODE -ne 0) { throw "$Step failed" }
}

if (-not (Get-Command helm -ErrorAction SilentlyContinue)) {
    # Helm was installed after this shell was opened.
    $env:Path += ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
}

if ((kind get clusters) -notcontains 'aiops') {
    Invoke-Step 'Create cluster' { kind create cluster --config "$PSScriptRoot\cluster.yaml" --wait 120s }
}
kubectl --context $context create namespace aiops --dry-run=client -o yaml | kubectl --context $context apply -f - | Out-Null
if (-not (Test-Path "$root\.env")) { Copy-Item "$root\.env.example" "$root\.env" }
foreach ($key in 'ADMIN_PASSWORD', 'SESSION_SECRET') {
    if (-not (Select-String -Path "$root\.env" -Pattern "^$key=.+" -Quiet)) {
        $bytes = New-Object byte[] 18
        [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
        $value = [Convert]::ToBase64String($bytes).Replace('+', 'x').Replace('/', 'y')
        $lines = @(Get-Content "$root\.env" | Where-Object { $_ -notmatch "^$key=" }) + "$key=$value"
        [IO.File]::WriteAllLines("$root\.env", $lines)
        Write-Host "Generated $key in .env"
    }
}
# Secrets go straight from the ignored .env file to the cluster, never through Helm.
Invoke-Step 'Store secrets' {
    kubectl --context $context -n aiops create secret generic aiops-secrets --from-env-file="$root\.env" --dry-run=client -o yaml |
        kubectl --context $context apply -f - | Out-Null
}
if ($FromGit) {
    if (helm --kube-context $context list -n aiops -q) {
        Invoke-Step 'Hand over from Helm to Argo CD' { helm --kube-context $context uninstall aiops -n aiops --wait }
    }
    kubectl --context $context create namespace argocd --dry-run=client -o yaml | kubectl --context $context apply -f - | Out-Null
    Invoke-Step 'Install Argo CD' {
        kubectl --context $context apply -n argocd --server-side --force-conflicts -f https://raw.githubusercontent.com/argoproj/argo-cd/v3.6.7/manifests/install.yaml | Out-Null
    }
    # Not used here, and memory is tight on a laptop.
    kubectl --context $context -n argocd scale deploy argocd-dex-server argocd-notifications-controller argocd-applicationset-controller --replicas=0 | Out-Null
    kubectl --context $context -n argocd patch configmap argocd-cm --type merge -p '{\"data\":{\"timeout.reconciliation\":\"60s\",\"timeout.reconciliation.jitter\":\"0s\"}}' | Out-Null
    Invoke-Step 'Apply Argo CD settings' { kubectl --context $context -n argocd rollout restart statefulset/argocd-application-controller deploy/argocd-repo-server }
    Invoke-Step 'Wait for Argo CD' { kubectl --context $context -n argocd rollout status statefulset/argocd-application-controller --timeout=240s }
    Invoke-Step 'Wait for Argo CD' { kubectl --context $context -n argocd rollout status deploy/argocd-repo-server --timeout=240s }
    Invoke-Step 'Create application' { kubectl --context $context apply -f "$root\deploy\argocd\application.yaml" }
    Invoke-Step 'Wait for the first sync' { kubectl --context $context -n argocd wait application/aiops --for=jsonpath='{.status.sync.status}'=Synced --timeout=300s }
    Invoke-Step 'Wait for healthy pods' { kubectl --context $context -n argocd wait application/aiops --for=jsonpath='{.status.health.status}'=Healthy --timeout=300s }
} else {
    if (kubectl --context $context get crd applications.argoproj.io --ignore-not-found -o name) {
        Invoke-Step 'Hand over from Argo CD to Helm' { kubectl --context $context -n argocd delete application aiops --ignore-not-found --timeout=180s }
    }
    Invoke-Step 'Build images' { docker compose --project-directory "$root" build --quiet }

    # A tag per image content, so pods are replaced exactly when their image changed.
    $sets = @()
    foreach ($name in 'dashboard', 'backend', 'testapp') {
        $id = (docker image inspect "aiops-${name}:dev" --format '{{.Id}}').Split(':')[1].Substring(0, 12)
        docker tag "aiops-${name}:dev" "aiops-${name}:$id"
        Invoke-Step "Load $name" { kind load docker-image "aiops-${name}:$id" --name aiops }
        $sets += '--set', "images.$name.tag=$id"
    }
    Invoke-Step 'Install chart' { helm --kube-context $context upgrade --install aiops "$root\deploy\chart" -n aiops --wait --timeout 4m @sets }
}
Write-Host 'Ready: dashboard http://localhost:8080, Grafana http://localhost:3000. The login password is ADMIN_PASSWORD in .env.'
