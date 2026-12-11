"""Tests for gitops_guard. Run: python guard/test_guard.py"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from gitops_guard import check_doc, scan_text  # noqa: E402


def deployment(**container_overrides):
    container = {
        "name": "web",
        "image": "nginx:1.27",
        "resources": {"requests": {"cpu": "10m"}, "limits": {"memory": "64Mi"}},
        "readinessProbe": {}, "livenessProbe": {},
        "securityContext": {"runAsNonRoot": True, "allowPrivilegeEscalation": False,
                            "readOnlyRootFilesystem": True},
    }
    container.update(container_overrides)
    return {"kind": "Deployment", "metadata": {"name": "t"},
            "spec": {"replicas": 2, "template": {"spec": {"containers": [container]}}}}


def rules(doc):
    return {f.rule for f in check_doc(doc, "t.yaml") if f.level == "error"}


class GuardTests(unittest.TestCase):
    def test_good_deployment_has_no_errors(self):
        self.assertEqual(rules(deployment()), set())

    def test_latest_tag_rejected(self):
        self.assertIn("no-latest-tag", rules(deployment(image="nginx:latest")))
        self.assertIn("no-latest-tag", rules(deployment(image="nginx")))

    def test_digest_is_accepted(self):
        self.assertNotIn("no-latest-tag", rules(deployment(image="nginx@sha256:abc")))

    def test_missing_memory_limit(self):
        self.assertIn("memory-limit", rules(deployment(resources={})))

    def test_privileged_and_root(self):
        r = rules(deployment(securityContext={"privileged": True}))
        self.assertTrue({"privileged", "run-as-non-root"} <= r)

    def test_plain_secret_rejected(self):
        doc = {"kind": "Secret", "metadata": {"name": "s"}, "data": {"a": "Yg=="}}
        self.assertIn("plain-secret", rules(doc))

    def test_scan_text_multi_document(self):
        text = (
            "kind: Secret\nmetadata: {name: s}\nstringData: {a: b}\n"
            "---\n"
            "kind: Service\nmetadata: {name: svc}\n"
        )
        findings = scan_text(text, "<stdin>")
        self.assertEqual([f.rule for f in findings], ["plain-secret"])
        self.assertEqual(findings[0].file, "<stdin>")

    def test_invalid_yaml_is_an_error(self):
        findings = scan_text("kind: [unclosed", "bad.yaml")
        self.assertEqual(findings[0].rule, "invalid-yaml")


if __name__ == "__main__":
    unittest.main()
