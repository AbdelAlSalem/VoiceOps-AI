# Security scope

VoiceOps AI is a single-user loopback portfolio prototype for fictional data. Run the application through `scripts/start.ps1`, which binds FastAPI to `127.0.0.1`. It has no production account authentication or tenant isolation. The public repository carries source, project screenshots and fictional fixtures. Model weights, uploads, databases, credentials and recordings belong in local runtime storage.

## Dependency audit

The December 16, 2026 Python audit reported nine entries representing eight unique advisories in the resolved set of 105 packages. The npm audit reported zero vulnerabilities. ChromaDB 1.5.9 and its transitive dependency `orjson` 3.13.0 had no published patched releases at audit time. These package-level findings remain visible in scanner output.

| Reported package | Scope in this release |
| --- | --- |
| ChromaDB 1.5.9 | The advisories affect standalone Chroma HTTP collection operations, remote embedding configuration and server authorization. VoiceOps has its own loopback FastAPI API. It explicitly selects Chroma's embedded Rust client, supplies local Ollama vectors, disables Chroma's embedding function and never starts the Chroma server. The persistent-index regression runs with a conflicting HTTP client environment setting and verifies the embedded API remains active. [CVE-2026-45829](https://github.com/advisories/GHSA-f4j7-r4q5-qw2c) · [CVE-2026-45833](https://github.com/advisories/GHSA-36p7-vc44-83pf) · [CVE-2026-45830](https://github.com/advisories/GHSA-2wm9-hf6c-p5cr) · [CVE-2026-45831](https://github.com/advisories/GHSA-xph7-9rjv-w5fr). |
| `orjson` 3.13.0 | FastAPI imports the optional module, while VoiceOps uses its default JSON response class. The Chroma HTTP implementations use the affected serialization functions. The persistent-index regression verifies indexing, search, reopening, re-indexing and deletion with both `orjson` functions disabled. [CVE-2026-111186](https://github.com/advisories/GHSA-gxwc-9pfr-x84p) · [CVE-2026-111189](https://github.com/advisories/GHSA-xx49-6mph-j9xm) · [CVE-2026-111182](https://github.com/advisories/GHSA-8w9h-qcf8-jg86) · [CVE-2026-120506](https://github.com/advisories/GHSA-x24x-6cph-g679). |

The assessment applies to the shipped embedded configuration. Running Chroma as a separate HTTP service requires its own dependency and security review.
