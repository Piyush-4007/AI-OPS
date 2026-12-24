#!/bin/sh
# Deploys the pushed main branch to the cluster made by "terraform apply", with Argo CD.
set -e
cd "$(dirname "$0")/../.."
K="kubectl --context aiops-demo"
aws eks update-kubeconfig --region us-east-1 --name aiops-demo --alias aiops-demo > /dev/null
$K create namespace aiops --dry-run=client -o yaml | $K apply -f - > /dev/null
$K create namespace argocd --dry-run=client -o yaml | $K apply -f - > /dev/null
$K -n aiops create secret generic aiops-secrets --from-env-file=.env --dry-run=client -o yaml | $K apply -f - > /dev/null
$K apply -n argocd --server-side --force-conflicts -f https://raw.githubusercontent.com/argoproj/argo-cd/v3.6.7/manifests/install.yaml > /dev/null
$K -n argocd rollout status statefulset/argocd-application-controller --timeout=240s
$K -n argocd rollout status deploy/argocd-repo-server --timeout=240s
sed 's/values-release.yaml\]/values-release.yaml, values-aws.yaml]/' deploy/argocd/application.yaml | $K apply -f - 2> /dev/null
$K -n argocd wait application/aiops --for=jsonpath='{.status.sync.status}'=Synced --timeout=300s
$K -n argocd wait application/aiops --for=jsonpath='{.status.health.status}'=Healthy --timeout=300s
echo "Open the dashboard with: kubectl --context aiops-demo -n aiops port-forward svc/dashboard 8090:80"
