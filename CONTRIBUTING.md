# Contributing

Start with [the moved promise](README.md#try-a-moved-promise). The first question in a change is which decision should differ and which evidence was available at the time.

1. Check existing issues. A focused fix can go directly to a pull request. For policy changes, describe the case and expected outcome first.
2. Add a minimal fictional input and an independently calculated expectation. Include the original count, frozen count, scored releases and exclusions where relevant. Keep blank dates unknown. Check a neighboring case that should stay unchanged.
3. Keep calculation code independent of file access and report rendering. Preserve the [CSV contract](SPEC.md) and update the [usage examples](docs/usage.md) for interface changes.
4. Run `python verify.py --run python app.py` and `python -m unittest discover`. Follow the [build and browser checks](docs/checks.md) for packaging or report changes. State what you ran and what remains untested.

Git accepts only explicitly listed files in this project. Add a reviewed path to `.gitignore` with a leading `!/`, including any new parent directories. For distributable files update both `MANIFEST.in` and `tools/release.py`, plus wheel data in `pyproject.toml` where needed. Inspect the staged filenames and diff.

Keep exports, logs, local paths, credentials and identifiable records out of issues, commits and screenshots. Use synthetic data. Check the rights and licenses for anything you contribute and document third-party origins. Contributions are submitted under [Apache-2.0](LICENSE).

Follow the [community guidelines](CODE_OF_CONDUCT.md). Use [private reporting](SECURITY.md) for security concerns.
