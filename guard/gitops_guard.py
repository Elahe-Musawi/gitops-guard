#!/usr/bin/env python3
"""gitops-guard: a tiny policy gate for Kubernetes manifests.

Run it in CI (pull request) so that bad manifests never reach the branch
that Argo CD / Flux watches.

Usage:
    python guard/gitops_guard.py k8s/            # scan a directory
    python guard/gitops_guard.py a.yaml b.yaml   # scan files
    python guard/gitops_guard.py k8s/ --format json
    kubectl kustomize k8s/overlays/prod | python guard/gitops_guard.py -   # rendered overlay

Exit code: 0 = no errors, 1 = at least one error (warnings do not fail).
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, asdict
from pathlib import Path

import yaml

WORKLOADS = {"Deployment", "StatefulSet", "DaemonSet", "Job", "ReplicaSet"}


@dataclass
class Finding:
    level: str  # "error" | "warning"
    rule: str
    file: str
    resource: str
    message: str


def pod_spec(doc: dict) -> dict | None:
    kind = doc.get("kind")
    spec = doc.get("spec") or {}
    if kind == "Pod":
        return spec
    if kind == "CronJob":
        return (((spec.get("jobTemplate") or {}).get("spec") or {}).get("template") or {}).get("spec")
    if kind in WORKLOADS:
        return (spec.get("template") or {}).get("spec")
    return None


def image_tag(image: str) -> str | None:
    if "@sha256:" in image:
        return "digest"
    last = image.rsplit("/", 1)[-1]
    return last.split(":", 1)[1] if ":" in last else None


def check_container(c: dict, spec: dict, add) -> None:
    name = c.get("name", "?")
    tag = image_tag(c.get("image", ""))
    if tag is None or tag == "latest":
        add("error", "no-latest-tag", f"container '{name}': image must have a pinned tag (not latest/empty)")

    res = c.get("resources") or {}
    if not (res.get("limits") or {}).get("memory"):
        add("error", "memory-limit", f"container '{name}': missing resources.limits.memory")
    if not (res.get("requests") or {}).get("cpu"):
        add("warning", "cpu-request", f"container '{name}': missing resources.requests.cpu")

    if not c.get("readinessProbe"):
        add("warning", "readiness-probe", f"container '{name}': no readinessProbe")
    if not c.get("livenessProbe"):
        add("warning", "liveness-probe", f"container '{name}': no livenessProbe")

    sc = c.get("securityContext") or {}
    psc = spec.get("securityContext") or {}
    if sc.get("privileged"):
        add("error", "privileged", f"container '{name}': privileged containers are not allowed")
    if sc.get("allowPrivilegeEscalation", True):
        add("warning", "privilege-escalation", f"container '{name}': set allowPrivilegeEscalation: false")
    run_as_non_root = sc.get("runAsNonRoot", psc.get("runAsNonRoot"))
    if not run_as_non_root:
        add("error", "run-as-non-root", f"container '{name}': must set runAsNonRoot: true")
    if not sc.get("readOnlyRootFilesystem"):
        add("warning", "readonly-rootfs", f"container '{name}': consider readOnlyRootFilesystem: true")


def check_doc(doc: dict, path: str) -> list[Finding]:
    kind = doc.get("kind", "?")
    name = (doc.get("metadata") or {}).get("name", "?")
    resource = f"{kind}/{name}"
    out: list[Finding] = []

    def add(level: str, rule: str, msg: str) -> None:
        out.append(Finding(level, rule, path, resource, msg))

    if kind == "Secret" and doc.get("data") or kind == "Secret" and doc.get("stringData"):
        add("error", "plain-secret", "Secret with inline data in Git; use SealedSecrets / External Secrets / SOPS")

    spec = pod_spec(doc)
    if spec is not None:
        if spec.get("hostNetwork"):
            add("error", "host-network", "hostNetwork: true is not allowed")
        for c in (spec.get("containers") or []) + (spec.get("initContainers") or []):
            check_container(c, spec, add)
        if kind == "Deployment" and (doc.get("spec") or {}).get("replicas", 1) < 2:
            add("warning", "replicas", "replicas < 2: no high availability")
    return out


def iter_files(targets: list[str]):
    for t in targets:
        p = Path(t)
        if p.is_dir():
            yield from sorted([*p.rglob("*.yaml"), *p.rglob("*.yml")])
        elif p.is_file():
            yield p


def scan_text(text: str, source: str) -> list[Finding]:
    try:
        docs = list(yaml.safe_load_all(text))
    except yaml.YAMLError as e:
        return [Finding("error", "invalid-yaml", source, "-", str(e).splitlines()[0])]
    findings: list[Finding] = []
    for doc in docs:
        if isinstance(doc, dict) and doc.get("kind"):
            findings.extend(check_doc(doc, source))
    return findings


def scan(targets: list[str]) -> list[Finding]:
    findings: list[Finding] = []
    if "-" in targets:  # read rendered manifests (e.g. from kustomize) from stdin
        findings.extend(scan_text(sys.stdin.read(), "<stdin>"))
        targets = [t for t in targets if t != "-"]
    for f in iter_files(targets):
        if f.name.startswith("kustomization"):
            continue  # kustomize config, not a k8s resource
        findings.extend(scan_text(f.read_text(), str(f)))
    return findings


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="+", help="files or directories; use - to read from stdin")
    ap.add_argument("--format", choices=["text", "json"], default="text")
    ap.add_argument("--strict", action="store_true", help="treat warnings as errors")
    args = ap.parse_args()

    findings = scan(args.paths)
    if args.format == "json":
        print(json.dumps([asdict(x) for x in findings], indent=2))
    else:
        for x in findings:
            icon = "❌" if x.level == "error" else "⚠️ "
            print(f"{icon} [{x.rule}] {x.resource} ({x.file}): {x.message}")
        errs = sum(x.level == "error" for x in findings)
        warns = len(findings) - errs
        print(f"\n{errs} error(s), {warns} warning(s)")

    failing = [x for x in findings if x.level == "error" or args.strict]
    return 1 if failing else 0


if __name__ == "__main__":
    sys.exit(main())
