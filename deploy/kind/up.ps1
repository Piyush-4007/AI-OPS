# Creates the local cluster if needed, then builds and installs AIOps. Safe to run again.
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
Invoke-Step 'Build images' { docker compose --project-directory "$root" build --quiet }

# A tag per image content, so pods are replaced exactly when their image changed.
$sets = @()
foreach ($name in 'dashboard', 'backend', 'testapp') {
    $id = (docker image inspect "aiops-${name}:dev" --format '{{.Id}}').Split(':')[1].Substring(0, 12)
    docker tag "aiops-${name}:dev" "aiops-${name}:$id"
    Invoke-Step "Load $name" { kind load docker-image "aiops-${name}:$id" --name aiops }
    $sets += '--set', "images.$name.tag=$id"
}

kubectl --context $context create namespace aiops --dry-run=client -o yaml | kubectl --context $context apply -f - | Out-Null
if (Test-Path "$root\.env") {
    # Secrets go straight from the ignored .env file to the cluster, never through Helm.
    Invoke-Step 'Store secrets' {
        kubectl --context $context -n aiops create secret generic aiops-secrets --from-env-file="$root\.env" --dry-run=client -o yaml |
            kubectl --context $context apply -f - | Out-Null
    }
}
Invoke-Step 'Install chart' { helm --kube-context $context upgrade --install aiops "$root\deploy\chart" -n aiops --wait --timeout 4m @sets }
Write-Host 'Ready: dashboard http://localhost:8080, Grafana http://localhost:3000'
