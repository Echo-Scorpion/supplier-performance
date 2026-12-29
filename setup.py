"""Keep direct wheel builds on the same file list as the source archive."""

from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py


class ReviewedModules(build_py):
    def find_package_modules(self, package, package_dir):
        rules = Path("MANIFEST.in").read_text(encoding="utf-8").splitlines()
        allowed = {rule.removeprefix("include ") for rule in rules if rule.startswith("include ")}
        return [
            module
            for module in super().find_package_modules(package, package_dir)
            if Path(module[2]).as_posix() in allowed
        ]


setup(cmdclass={"build_py": ReviewedModules})
