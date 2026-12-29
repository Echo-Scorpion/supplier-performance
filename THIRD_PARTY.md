# Source and third-party provenance

The analyzer, offline report scripts and stylesheet are project sources. The Python package uses the standard library. No external JavaScript, fonts, browser binaries, datasets or third-party libraries are bundled. Report typography uses fonts available on the reader's system.

## Examples and screenshot

The six CSV packets and paired JSON answers were created as fictional acceptance examples for this project. The planning scenarios, cost assumptions, supplier names, plant labels and release identifiers are synthetic too. They do not represent customer records or de-identified operational exports. The history generator uses a fixed random seed. See [the decisions and reproduction commands](https://github.com/Echo-Scorpion/supplier-performance/blob/main/docs/checks.md).

[The screenshot](https://github.com/Echo-Scorpion/supplier-performance/blob/main/docs/held.png) is an existing capture of the project's own offline report using [case 02](https://github.com/Echo-Scorpion/supplier-performance/tree/main/examples/02-held-and-open/) through 2027-01-15. It shows one completed delivery awaiting clearance and one open release. Running `python -m tools.demo` followed by `npm test` with the [browser prerequisites](https://github.com/Echo-Scorpion/supplier-performance/blob/main/docs/checks.md#browser-checks) produces `work/browser/held.png`. Rendering can vary with browser version and installed fonts.

## Separately installed tools

| Tool | Purpose | Upstream license or notices |
| --- | --- | --- |
| [Python](https://www.python.org/) | Runtime and standard library | [PSF and included notices](https://docs.python.org/3/license.html) |
| [setuptools](https://pypi.org/project/setuptools/80.9.0/) | Build backend | MIT |
| [Ruff](https://github.com/astral-sh/ruff/tree/0.14.10) | Lint and formatting | MIT |
| [Node.js](https://nodejs.org/) and [npm CLI](https://github.com/npm/cli) | Browser test tooling | MIT with included notices and Artistic-2.0 respectively |
| [Playwright and playwright-core](https://github.com/microsoft/playwright) | Browser automation | Apache-2.0 |
| [Chromium](https://www.chromium.org/) | Offline rendering checks | [BSD-style license and component notices](https://chromium.googlesource.com/chromium/src/+/main/LICENSE) |
| [checkout](https://github.com/actions/checkout), [setup-python](https://github.com/actions/setup-python), [setup-node](https://github.com/actions/setup-node) | GitHub-hosted checks | MIT |

The build and test tools retain their upstream licenses. The source archive carries dependency specifications and integrity hashes. No tool installation is redistributed with the analyzer.
