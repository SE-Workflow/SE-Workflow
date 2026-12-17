"""抓取固定版本的真实工业设计规格，供 M5 回归/审计使用。

语料只用于本地测试：每个条目记录仓库、commit、原始 URL、许可证和内容
SHA-256。GitHub 仓库使用固定 commit，避免“今天能跑、明天源文变了”。
IETF RFC 使用 RFC Editor 的稳定文本地址。
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "tests" / "fixtures" / "industrial_specs"
SOURCES = OUT / "sources.json"

K8S_SHA = "0401c21e513817f9488b979a6f344b0688e7b39c"
PEP_SHA = "fdd929a15027c564ee31691f773d47509f6c6cb7"
RUST_SHA = "21abb49e2d1942abb598e0d0182a8683e1098193"
REACT_SHA = "c15bc9df5afa8fd1dca6e5fd1c2ed073f7a9bd79"
GO_SHA = "83ee2aaf9fdcc1a1cf4bb4d20216fc979635cf04"
OTEL_SHA = "67dc8ec420cf85ca80d03e578ffe9fdf528f202c"

SPECS = [
    # Kubernetes enhancements: 15 份，覆盖多个 SIG、多个规模。
    ("k8s-3521", "Kubernetes KEP-3521 Pod Scheduling Readiness", "kubernetes/enhancements", K8S_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/kubernetes/enhancements/{K8S_SHA}/keps/sig-scheduling/3521-pod-scheduling-readiness/README.md", "markdown", "KEP"),
    ("k8s-3221", "Kubernetes KEP-3221 Structured Authorization Configuration", "kubernetes/enhancements", K8S_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/kubernetes/enhancements/{K8S_SHA}/keps/sig-auth/3221-structured-authorization-configuration/README.md", "markdown", "KEP"),
    ("k8s-3331", "Kubernetes KEP-3331 Structured Authentication Configuration", "kubernetes/enhancements", K8S_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/kubernetes/enhancements/{K8S_SHA}/keps/sig-auth/3331-structured-authentication-configuration/README.md", "markdown", "KEP"),
    ("k8s-3962", "Kubernetes KEP-3962 Mutating Admission Policies", "kubernetes/enhancements", K8S_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/kubernetes/enhancements/{K8S_SHA}/keps/sig-api-machinery/3962-mutating-admission-policies/README.md", "markdown", "KEP"),
    ("k8s-3488", "Kubernetes KEP-3488 CEL Admission Control", "kubernetes/enhancements", K8S_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/kubernetes/enhancements/{K8S_SHA}/keps/sig-api-machinery/3488-cel-admission-control/README.md", "markdown", "KEP"),
    ("k8s-1040", "Kubernetes KEP-1040 Priority and Fairness", "kubernetes/enhancements", K8S_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/kubernetes/enhancements/{K8S_SHA}/keps/sig-api-machinery/1040-priority-and-fairness/README.md", "markdown", "KEP"),
    ("k8s-3157", "Kubernetes KEP-3157 Watch List", "kubernetes/enhancements", K8S_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/kubernetes/enhancements/{K8S_SHA}/keps/sig-api-machinery/3157-watch-list/README.md", "markdown", "KEP"),
    ("k8s-2255", "Kubernetes KEP-2255 Pod Cost", "kubernetes/enhancements", K8S_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/kubernetes/enhancements/{K8S_SHA}/keps/sig-apps/2255-pod-cost/README.md", "markdown", "KEP"),
    ("k8s-1209", "Kubernetes KEP-1209 Metrics Stability", "kubernetes/enhancements", K8S_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/kubernetes/enhancements/{K8S_SHA}/keps/sig-instrumentation/1209-metrics-stability/README.md", "markdown", "KEP"),
    ("k8s-2595", "Kubernetes KEP-2595 Expanded DNS Config", "kubernetes/enhancements", K8S_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/kubernetes/enhancements/{K8S_SHA}/keps/sig-network/2595-expanded-dns-config/README.md", "markdown", "KEP"),
    ("k8s-3668", "Kubernetes KEP-3668 Reserved Service NodePort Range", "kubernetes/enhancements", K8S_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/kubernetes/enhancements/{K8S_SHA}/keps/sig-network/3668-reserved-service-nodeport-range/README.md", "markdown", "KEP"),
    ("k8s-3836", "Kubernetes KEP-3836 Kube-proxy Ingress Connectivity Reliability", "kubernetes/enhancements", K8S_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/kubernetes/enhancements/{K8S_SHA}/keps/sig-network/3836-kube-proxy-improved-ingress-connectivity-reliability/README.md", "markdown", "KEP"),
    ("k8s-4444", "Kubernetes KEP-4444 Service Traffic Distribution", "kubernetes/enhancements", K8S_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/kubernetes/enhancements/{K8S_SHA}/keps/sig-network/4444-service-traffic-distribution/README.md", "markdown", "KEP"),
    ("k8s-4680", "Kubernetes KEP-4680 Resource Health in Pod Status", "kubernetes/enhancements", K8S_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/kubernetes/enhancements/{K8S_SHA}/keps/sig-node/4680-add-resource-health-to-pod-status/README.md", "markdown", "KEP"),
    ("k8s-2379", "Kubernetes KEP-2379 kubectl Plugins", "kubernetes/enhancements", K8S_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/kubernetes/enhancements/{K8S_SHA}/keps/sig-cli/2379-kubectl-plugins/README.md", "markdown", "KEP"),
    # PEPs: 9 份 RST，覆盖语言特性、打包、类型系统、风格规范。
    ("pep-0484", "PEP 484 Type Hints", "python/peps", PEP_SHA, "PSF/PEPS",
     f"https://raw.githubusercontent.com/python/peps/{PEP_SHA}/peps/pep-0484.rst", "rst", "PEP"),
    ("pep-0517", "PEP 517 Build System Interface", "python/peps", PEP_SHA, "PSF/PEPS",
     f"https://raw.githubusercontent.com/python/peps/{PEP_SHA}/peps/pep-0517.rst", "rst", "PEP"),
    ("pep-0572", "PEP 572 Assignment Expressions", "python/peps", PEP_SHA, "PSF/PEPS",
     f"https://raw.githubusercontent.com/python/peps/{PEP_SHA}/peps/pep-0572.rst", "rst", "PEP"),
    ("pep-0634", "PEP 634 Structural Pattern Matching", "python/peps", PEP_SHA, "PSF/PEPS",
     f"https://raw.githubusercontent.com/python/peps/{PEP_SHA}/peps/pep-0634.rst", "rst", "PEP"),
    ("pep-0646", "PEP 646 Variadic Generics", "python/peps", PEP_SHA, "PSF/PEPS",
     f"https://raw.githubusercontent.com/python/peps/{PEP_SHA}/peps/pep-0646.rst", "rst", "PEP"),
    ("pep-0695", "PEP 695 Type Parameter Syntax", "python/peps", PEP_SHA, "PSF/PEPS",
     f"https://raw.githubusercontent.com/python/peps/{PEP_SHA}/peps/pep-0695.rst", "rst", "PEP"),
    ("pep-0544", "PEP 544 Protocols", "python/peps", PEP_SHA, "PSF/PEPS",
     f"https://raw.githubusercontent.com/python/peps/{PEP_SHA}/peps/pep-0544.rst", "rst", "PEP"),
    ("pep-3102", "PEP 3102 Keyword-Only Arguments", "python/peps", PEP_SHA, "PSF/PEPS",
     f"https://raw.githubusercontent.com/python/peps/{PEP_SHA}/peps/pep-3102.rst", "rst", "PEP"),
    ("pep-0008", "PEP 8 Style Guide", "python/peps", PEP_SHA, "PSF/PEPS",
     f"https://raw.githubusercontent.com/python/peps/{PEP_SHA}/peps/pep-0008.rst", "rst", "PEP"),
    # Rust RFCs: 8 份，典型的 Motivation / Reference-level / Alternatives 结构。
    ("rust-2904", "Rust RFC 2904 Compiler Major Change Process", "rust-lang/rfcs", RUST_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/rust-lang/rfcs/{RUST_SHA}/text/2904-compiler-major-change-process.md", "markdown", "RFC"),
    ("rust-2856", "Rust RFC 2856 Project Groups", "rust-lang/rfcs", RUST_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/rust-lang/rfcs/{RUST_SHA}/text/2856-project-groups.md", "markdown", "RFC"),
    ("rust-3143", "Rust RFC 3143 Cargo Weak Namespaced Features", "rust-lang/rfcs", RUST_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/rust-lang/rfcs/{RUST_SHA}/text/3143-cargo-weak-namespaced-features.md", "markdown", "RFC"),
    ("rust-2451", "Rust RFC 2451 Re-rebalancing Coherence", "rust-lang/rfcs", RUST_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/rust-lang/rfcs/{RUST_SHA}/text/2451-re-rebalancing-coherence.md", "markdown", "RFC"),
    ("rust-3027", "Rust RFC 3027 Infallible Promotion", "rust-lang/rfcs", RUST_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/rust-lang/rfcs/{RUST_SHA}/text/3027-infallible-promotion.md", "markdown", "RFC"),
    ("rust-2909", "Rust RFC 2909 Destructuring Assignment", "rust-lang/rfcs", RUST_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/rust-lang/rfcs/{RUST_SHA}/text/2909-destructuring-assignment.md", "markdown", "RFC"),
    ("rust-2005", "Rust RFC 2005 Match Ergonomics", "rust-lang/rfcs", RUST_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/rust-lang/rfcs/{RUST_SHA}/text/2005-match-ergonomics.md", "markdown", "RFC"),
    ("rust-1733", "Rust RFC 1733 Trait Alias", "rust-lang/rfcs", RUST_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/rust-lang/rfcs/{RUST_SHA}/text/1733-trait-alias.md", "markdown", "RFC"),
    # React RFCs: 7 份，API/框架设计。
    ("react-0002", "React RFC 0002 New Context API", "reactjs/rfcs", REACT_SHA, "MIT",
     f"https://raw.githubusercontent.com/reactjs/rfcs/{REACT_SHA}/text/0002-new-version-of-context.md", "markdown", "RFC"),
    ("react-0030", "React RFC 0030 Ref Forwarding", "reactjs/rfcs", REACT_SHA, "MIT",
     f"https://raw.githubusercontent.com/reactjs/rfcs/{REACT_SHA}/text/0030-ref-forwarding.md", "markdown", "RFC"),
    ("react-0068", "React RFC 0068 React Hooks", "reactjs/rfcs", REACT_SHA, "MIT",
     f"https://raw.githubusercontent.com/reactjs/rfcs/{REACT_SHA}/text/0068-react-hooks.md", "markdown", "RFC"),
    ("react-0147", "React RFC 0147 useMutableSource", "reactjs/rfcs", REACT_SHA, "MIT",
     f"https://raw.githubusercontent.com/reactjs/rfcs/{REACT_SHA}/text/0147-use-mutable-source.md", "markdown", "RFC"),
    ("react-0188", "React RFC 0188 Server Components", "reactjs/rfcs", REACT_SHA, "MIT",
     f"https://raw.githubusercontent.com/reactjs/rfcs/{REACT_SHA}/text/0188-server-components.md", "markdown", "RFC"),
    ("react-0212", "React RFC 0212 React 18", "reactjs/rfcs", REACT_SHA, "MIT",
     f"https://raw.githubusercontent.com/reactjs/rfcs/{REACT_SHA}/text/0212-react-18.md", "markdown", "RFC"),
    ("react-0213", "React RFC 0213 Suspense in React 18", "reactjs/rfcs", REACT_SHA, "MIT",
     f"https://raw.githubusercontent.com/reactjs/rfcs/{REACT_SHA}/text/0213-suspense-in-react-18.md", "markdown", "RFC"),
    # Go design docs: 6 份，语言/运行时/安全/打包设计。
    ("go-15292", "Go Proposal 15292 Generics", "golang/proposal", GO_SHA, "BSD-3-Clause",
     f"https://raw.githubusercontent.com/golang/proposal/{GO_SHA}/design/15292-generics.md", "markdown", "design"),
    ("go-16339", "Go Proposal 16339 Alias Declarations", "golang/proposal", GO_SHA, "BSD-3-Clause",
     f"https://raw.githubusercontent.com/golang/proposal/{GO_SHA}/design/16339-alias-decls.md", "markdown", "design"),
    ("go-12166", "Go Proposal 12166 Subtests", "golang/proposal", GO_SHA, "BSD-3-Clause",
     f"https://raw.githubusercontent.com/golang/proposal/{GO_SHA}/design/12166-subtests.md", "markdown", "design"),
    ("go-12914", "Go Proposal 12914 Monotonic Time", "golang/proposal", GO_SHA, "BSD-3-Clause",
     f"https://raw.githubusercontent.com/golang/proposal/{GO_SHA}/design/12914-monotonic.md", "markdown", "design"),
    ("go-11502", "Go Proposal 11502 Security Policy", "golang/proposal", GO_SHA, "BSD-3-Clause",
     f"https://raw.githubusercontent.com/golang/proposal/{GO_SHA}/design/11502-securitypolicy.md", "markdown", "design"),
    ("go-14386", "Go Proposal 14386 Zip Package Archives", "golang/proposal", GO_SHA, "BSD-3-Clause",
     f"https://raw.githubusercontent.com/golang/proposal/{GO_SHA}/design/14386-zip-package-archives.md", "markdown", "design"),
    # OpenTelemetry OTEPs: 8 份，协议/数据模型/版本演进。
    ("otel-0001", "OpenTelemetry OTEP 0001 Telemetry Without Manual Instrumentation", "open-telemetry/oteps", OTEL_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/open-telemetry/oteps/{OTEL_SHA}/text/0001-telemetry-without-manual-instrumentation.md", "markdown", "OTEP"),
    ("otel-0035", "OpenTelemetry OTEP 0035 OpenTelemetry Protocol", "open-telemetry/oteps", OTEL_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/open-telemetry/oteps/{OTEL_SHA}/text/0035-opentelemetry-protocol.md", "markdown", "OTEP"),
    ("otel-0149", "OpenTelemetry OTEP 0149 Exponential Histogram", "open-telemetry/oteps", OTEL_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/open-telemetry/oteps/{OTEL_SHA}/text/0149-exponential-histogram.md", "markdown", "OTEP"),
    ("otel-0152", "OpenTelemetry OTEP 0152 Telemetry Schemas", "open-telemetry/oteps", OTEL_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/open-telemetry/oteps/{OTEL_SHA}/text/0152-telemetry-schemas.md", "markdown", "OTEP"),
    ("otel-0225", "OpenTelemetry OTEP 0225 Configuration", "open-telemetry/oteps", OTEL_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/open-telemetry/oteps/{OTEL_SHA}/text/0225-configuration.md", "markdown", "OTEP"),
    ("otel-0097", "OpenTelemetry OTEP 0097 Log Data Model", "open-telemetry/oteps", OTEL_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/open-telemetry/oteps/{OTEL_SHA}/text/logs/0097-log-data-model.md", "markdown", "OTEP"),
    ("otel-0256", "OpenTelemetry OTEP 0256 Entities Data Model", "open-telemetry/oteps", OTEL_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/open-telemetry/oteps/{OTEL_SHA}/text/entities/0256-entities-data-model.md", "markdown", "OTEP"),
    ("otel-0264", "OpenTelemetry OTEP 0264 Resource and Entities", "open-telemetry/oteps", OTEL_SHA, "Apache-2.0",
     f"https://raw.githubusercontent.com/open-telemetry/oteps/{OTEL_SHA}/text/entities/0264-resource-and-entities.md", "markdown", "OTEP"),
    # IETF RFC: 4 份，纯文本协议设计/规范。
    ("ietf-8446", "RFC 8446 TLS 1.3", "IETF", "RFC8446", "IETF Trust",
     "https://www.rfc-editor.org/rfc/rfc8446.txt", "text", "RFC"),
    ("ietf-9110", "RFC 9110 HTTP Semantics", "IETF", "RFC9110", "IETF Trust",
     "https://www.rfc-editor.org/rfc/rfc9110.txt", "text", "RFC"),
    ("ietf-7541", "RFC 7541 HPACK", "IETF", "RFC7541", "IETF Trust",
     "https://www.rfc-editor.org/rfc/rfc7541.txt", "text", "RFC"),
    ("ietf-9000", "RFC 9000 QUIC", "IETF", "RFC9000", "IETF Trust",
     "https://www.rfc-editor.org/rfc/rfc9000.txt", "text", "RFC"),
]


def _git(*args: str, cwd: Path, timeout: int = 180) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=env,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        timeout=timeout,
        check=False,
    )


def _github_parts(url: str) -> tuple[str, str, str] | None:
    prefix = "https://raw.githubusercontent.com/"
    if not url.startswith(prefix):
        return None
    owner, repo_name, sha, path = url[len(prefix):].split("/", 3)
    return f"{owner}/{repo_name}", sha, path


def fetch_github(repo: str, revision: str, path: str) -> bytes:
    """用 git 协议拉固定 commit 的单文件。

    raw.githubusercontent.com 在部分企业网络被断开，但 git:// 和 codeload
    可达。这里对每个仓库维护一个 partial clone 缓存，``git show`` 只按需
    拉取目标 blob，避免下载整棵仓库树。
    """
    cache_root = OUT.parent / ".git-cache"
    repo_dir = cache_root / repo.replace("/", "__")
    cache_root.mkdir(parents=True, exist_ok=True)
    if not (repo_dir / ".git").exists():
        repo_dir.mkdir(parents=True, exist_ok=True)
        init = _git("init", "-q", cwd=repo_dir)
        if init.returncode:
            raise RuntimeError(init.stderr.strip())
        remote = _git("remote", "add", "origin", f"https://github.com/{repo}.git", cwd=repo_dir)
        if remote.returncode:
            raise RuntimeError(remote.stderr.strip())
    else:
        expected = f"https://github.com/{repo}.git"
        current_remote = _git("remote", "get-url", "origin", cwd=repo_dir)
        if current_remote.returncode or current_remote.stdout.strip() != expected:
            fixed = _git("remote", "set-url", "origin", expected, cwd=repo_dir)
            if fixed.returncode:
                raise RuntimeError(fixed.stderr.strip())
    current = _git("rev-parse", "FETCH_HEAD", cwd=repo_dir)
    if current.returncode or current.stdout.strip() != revision:
        fetched = _git(
            "fetch", "--depth", "1", "--filter=blob:none", "origin", revision,
            cwd=repo_dir, timeout=240,
        )
        if fetched.returncode:
            raise RuntimeError(fetched.stderr.strip())
    shown = _git("show", f"{revision}:{path}", cwd=repo_dir)
    if shown.returncode:
        raise RuntimeError(shown.stderr.strip())
    return shown.stdout.encode("utf-8")


def fetch(url: str) -> bytes:
    parts = _github_parts(url)
    if parts is not None:
        return fetch_github(*parts)
    req = urllib.request.Request(url, headers={"User-Agent": "SE-Workflow-M5-audit/1.0"})
    with urllib.request.urlopen(req, timeout=90) as response:
        return response.read()


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    failures = []
    for spec_id, title, repo, revision, license_name, url, fmt, kind in SPECS:
        target = OUT / f"{spec_id}.{fmt if fmt != 'text' else 'txt'}"
        try:
            if target.exists() and target.stat().st_size > 0:
                payload = target.read_bytes()
            else:
                payload = fetch(url)
            if not payload.strip():
                raise ValueError("空内容")
            if payload.lstrip().startswith(b"<!DOCTYPE") or payload.lstrip().startswith(b"<html"):
                raise ValueError("返回 HTML 而不是原文")
            target.write_bytes(payload)
            text = payload.decode("utf-8-sig")
            rows.append({
                "id": spec_id,
                "title": title,
                "repo": repo,
                "revision": revision,
                "license": license_name,
                "url": url,
                "format": fmt,
                "kind": kind,
                "file": target.name,
                "bytes": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(),
                "lines": text.count("\n") + 1,
                "fetched_at": datetime.now(timezone.utc).isoformat(),
            })
            print(f"OK {spec_id:12s} {len(payload):8d} B  {title}")
        except Exception as exc:  # noqa: BLE001 - 下载失败必须逐条报告
            failures.append({"id": spec_id, "url": url, "error": repr(exc)})
            print(f"FAIL {spec_id}: {exc}", file=sys.stderr)

    SOURCES.write_text(
        json.dumps({"generated_at": datetime.now(timezone.utc).isoformat(), "specs": rows, "failures": failures},
                   ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"\n{len(rows)}/{len(SPECS)} 份写入 {SOURCES}")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
