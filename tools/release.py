"""Build an allowlisted source archive, then a wheel from that exact archive. No upload."""

import argparse
import os
import shutil
import subprocess
import sys
import tarfile
from email.parser import BytesParser
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
PACKETS = (
    "01-moved-promise",
    "02-held-and-open",
    "03-no-denominator",
    "04-clearance-too-early",
    "05-two-releases",
    "06-duplicate-receipt",
)
MODULES = """__init__ __main__ calendar cli csvio estimation evaluation evidence handoff ledger model options
           planning reporting stock storage workflow"""
RESOURCES = "common.js review.js evaluation.js theme.css"
TOOLS = "__init__ release smoke demo benchmark sensitivity generate_history"
TESTS = """archive contract decisions distribution evaluation evidence forecast handoff ledger options
           planning reports"""
SCENARIOS = """compare-options competing-jobs moved-requests pack-and-hold.expected pack-and-hold
             pack-and-return.expected pack-and-return planning-requests quality-options quantity-requests
             quantity-review.expected quantity-review"""
DOCS = "checks policy usage"
NOTICES = {"LICENSE", "NOTICE", "THIRD_PARTY.md"}
PACKAGE = "supplier_performance/"
SHARE = "share/supplier-performance/"


def module_files():
    return {PACKAGE + n + ".py" for n in MODULES.split()} | {
        PACKAGE + "resources/" + n for n in RESOURCES.split()
    }


def source_files():
    return module_files() | {
        "MANIFEST.in",
        "pyproject.toml",
        "setup.py",
        "requirements-dev.txt",
        "package.json",
        "package-lock.json",
        *NOTICES,
        "CONTRIBUTING.md",
        "CODE_OF_CONDUCT.md",
        "SECURITY.md",
        "README.md",
        "docs/held.png",
        "SPEC.md",
        "app.py",
        "verify.py",
        "tests/__init__.py",
        "tests/reports.cjs",
        *("tools/" + n + ".py" for n in TOOLS.split()),
        *("tests/test_" + n + ".py" for n in TESTS.split()),
        *("docs/" + n + ".md" for n in DOCS.split()),
        *("scenarios/" + n + ".json" for n in SCENARIOS.split()),
        *("expected/" + n + ".json" for n in PACKETS),
        *(f"examples/{n}/{file}.csv" for n in PACKETS for file in ("lines", "promises", "receipts")),
    }


def stage(source):
    # Only read the named files. Local exports can coexist with the sources.
    for rel in sorted(source_files()):
        src = ROOT / rel
        if not src.is_file() or src.is_symlink() or src.resolve() != src:
            raise ValueError(f"Expected a regular project file at {rel}")
        (source / rel).parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(src, source / rel)


def inspect_source(path, folder):
    expected = source_files()
    generated = {
        "PKG-INFO",
        "setup.cfg",
        *(
            "supplier_performance.egg-info/" + name
            for name in (
                "PKG-INFO",
                "SOURCES.txt",
                "top_level.txt",
                "dependency_links.txt",
                "entry_points.txt",
                "requires.txt",
            )
        ),
    }
    with tarfile.open(path) as archive:
        root = path.name.removesuffix(".tar.gz")
        files = set()
        for member in archive.getmembers():
            rel = PurePosixPath(member.name).relative_to(root).as_posix()
            if member.isdir():
                continue
            if not member.isfile() or rel in files or rel not in expected | generated:
                raise ValueError(f"Unexpected archive entry {rel}")
            files.add(rel)
            if rel in expected and archive.extractfile(member).read() != (ROOT / rel).read_bytes():
                raise ValueError(f"Source changed while building {rel}")
        if expected - files:
            raise ValueError(f"Missing source files {sorted(expected - files)}")
        archive.extractall(folder, filter="data")
    return folder / root


def inspect_wheel(path):
    prefix = path.name.split("-py3-")[0]
    allowed = module_files() | {
        prefix + ".data/data/" + SHARE + name
        for name in (
            "01-moved-promise.json",
            "SPEC.md",
            "pack-and-hold.json",
            "pack-and-hold.expected.json",
            "moved-requests.json",
            "examples/01-moved-promise/lines.csv",
            "examples/01-moved-promise/promises.csv",
            "examples/01-moved-promise/receipts.csv",
        )
    }
    allowed |= {
        prefix + ".dist-info/" + file
        for file in ("METADATA", "RECORD", "WHEEL", "entry_points.txt", "top_level.txt")
    }
    licenses = {prefix + ".dist-info/licenses/" + name: name for name in NOTICES}
    allowed.update(licenses)
    with ZipFile(path) as archive:
        actual = set(archive.namelist())
        if actual != allowed or len(actual) != len(archive.namelist()):
            raise ValueError(f"Review unexpected wheel contents {sorted(actual ^ allowed)}")
        for name, source in {**{m: m for m in module_files()}, **licenses}.items():
            if archive.read(name) != (ROOT / source).read_bytes():
                raise ValueError(f"Wheel file differs from project {name}")
        metadata = BytesParser().parsebytes(archive.read(prefix + ".dist-info/METADATA"))
        if (
            metadata["License-Expression"] != "Apache-2.0"
            or set(metadata.get_all("License-File", [])) != NOTICES
        ):
            raise ValueError("Check the wheel license metadata")


def build(source, kind, destination):
    code = f"import setuptools.build_meta as backend; import sys; backend.build_{kind}(sys.argv[1])"
    env = {**os.environ, "PIP_NO_INDEX": "1", "SOURCE_DATE_EPOCH": "1735689600"}
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    result = subprocess.run(
        [sys.executable, "-P", "-B", "-c", code, str(destination)],
        cwd=source,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    if result.returncode:
        raise RuntimeError(result.stdout[-3200:])


def release(directory):
    destination = Path(directory).resolve()
    with TemporaryDirectory(prefix="supply build ") as tmp:
        root = Path(tmp).resolve()
        source = root / "input"
        staging = root / "artifacts"
        staging.mkdir()
        stage(source)
        build(source, "sdist", staging)
        (archive,) = staging.glob("*.tar.gz")
        extracted = inspect_source(archive, root / "unpacked")
        build(extracted, "wheel", staging)
        (wheel,) = staging.glob("*.whl")
        inspect_wheel(wheel)
        destination.mkdir(exist_ok=True, parents=True)
        for item in (archive, wheel):
            target = destination / item.name
            if target.is_symlink() or target.is_dir():
                raise ValueError(f"Invalid distribution target {item.name}")
            with TemporaryDirectory(dir=destination) as folder:
                new = Path(folder) / item.name
                shutil.copyfile(item, new)
                os.replace(new, target)
            print("Verified", item.name, item.stat().st_size, "bytes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    release(parser.parse_args().output)
