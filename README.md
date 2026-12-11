# gitops-guard 🛡️

[![gitops-guard](https://github.com/Elahe-Musawi/gitops-guard/actions/workflows/guard.yaml/badge.svg)](https://github.com/Elahe-Musawi/gitops-guard/actions/workflows/guard.yaml)

A lightweight "guard" for Kubernetes manifests in a GitOps workflow. Before Argo CD syncs anything, GitHub Actions validates the manifests and blocks the Pull Request if serious security or quality issues are detected.
*A tiny policy gate for Kubernetes manifests: CI blocks bad YAML before Argo CD ever syncs it.*

```
Pull Request ──► GitHub Actions (gitops-guard) ──► merge to main ──► Argo CD ──► cluster
                   ❌ latest tag / no limits /
                      root / privileged / plain Secret
```

## Rules

| Rule | Level | Why |
|---|---|---|
| `no-latest-tag` | error | Deploys must be reproducible |
| `memory-limit` | error | One pod must not starve a node |
| `run-as-non-root` | error | Least privilege |
| `privileged`, `host-network` | error | Container escape surface |
| `plain-secret` | error | Secrets must never live in Git as plain data |
| `cpu-request`, probes, `readonly-rootfs`, `replicas` | warning | Best practice |

## Layout

```
guard/                 checker + unit tests (Python, only needs PyYAML)
k8s/base               demo app (Deployment + Service)
k8s/overlays/{dev,prod}  Kustomize overlays
argocd/application.yaml  Argo CD Application (auto-sync, self-heal)
.github/workflows/     CI
examples/              intentionally bad manifest to see the guard fail
```

## Use it

```bash
pip install -r requirements.txt
python guard/test_guard.py              # unit tests (or: pytest guard)
python guard/gitops_guard.py k8s/       # should pass
python guard/gitops_guard.py examples/  # should fail with 5 errors
python guard/gitops_guard.py k8s/ --strict --format json

# check an overlay after Kustomize patches are applied
kubectl kustomize k8s/overlays/prod | python guard/gitops_guard.py -
```

CI checks both the raw manifests and every rendered overlay in `k8s/overlays/`, so a patch that breaks a rule (e.g. a prod-only image tag `latest`) is caught too.

## GitOps part (Argo CD)

1. Edit `repoURL` in `argocd/application.yaml` to your repo.
2. `kubectl apply -f argocd/application.yaml`
3. Change replicas in `k8s/overlays/dev`, open a PR, watch the guard run, merge, and watch Argo CD sync.

## Ideas to extend

- Add a rule (e.g. require `app.kubernetes.io/name` label) in `guard/gitops_guard.py`.
- Add a prod Argo CD Application with manual sync.

---
Built as a hands-on project after completing *Kubernetes From Basics to Guru: GitOps* (Pearson, Coursera).
