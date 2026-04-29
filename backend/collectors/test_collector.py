"""Test coverage estimation and TODO/FIXME counting."""

import os
import re
from collections import defaultdict
from pathlib import Path
from sqlalchemy.orm import Session

from .base import BaseCollector, CollectorResult
from ..database.models import File, DebtMetric

TODO_RE = re.compile(r'\bTODO\b', re.IGNORECASE)
FIXME_RE = re.compile(r'\bFIXME\b', re.IGNORECASE)
HACK_RE = re.compile(r'\bHACK\b', re.IGNORECASE)
XXX_RE = re.compile(r'\bXXX\b', re.IGNORECASE)
BUG_RE = re.compile(r'\bBUG\b', re.IGNORECASE)

TEST_FILE_PATTERNS = ("test_", "_test", ".test.", ".spec.", "tests/")


def _is_test_file(file_path: str) -> bool:
    return any(pat in file_path for pat in TEST_FILE_PATTERNS)


def _guess_source_for_test(test_path: str) -> str:
    for pat in ("test_",):
        if pat in test_path:
            return test_path.replace(pat, "")
    for pat in ("_test.",):
        if pat in test_path:
            return test_path.replace(pat, ".")
    return test_path.replace("tests/", "src/", 1) if test_path.startswith("tests/") else ""


class TestCoverageCollector(BaseCollector):
    def __init__(self, db: Session, repository_id: int, repo_path: str, snapshot_id: int):
        super().__init__(db, repository_id, repo_path)
        self.snapshot_id = snapshot_id

    def can_run(self) -> bool:
        return os.path.isdir(self.repo_path)

    def collect(self) -> CollectorResult:
        try:
            source_extensions = {".py", ".js", ".ts", ".jsx", ".tsx", ".java", ".go"}
            test_files = []
            source_files = []
            module_tests = defaultdict(int)
            module_sources = defaultdict(int)
            module_test_nloc = defaultdict(int)
            module_source_nloc = defaultdict(int)
            module_todo = defaultdict(int)
            module_fixme = defaultdict(int)

            for root, dirs, files in os.walk(self.repo_path):
                dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__", "venv", ".git")]
                for fname in files:
                    ext = os.path.splitext(fname)[1].lower()
                    if ext not in source_extensions:
                        continue
                    full_path = os.path.join(root, fname)
                    rel = os.path.relpath(full_path, self.repo_path)
                    module = os.path.dirname(rel) or "root"
                    try:
                        with open(full_path, errors="ignore") as f:
                            content = f.read()
                    except Exception:
                        content = ""

                    todo_count = len(TODO_RE.findall(content))
                    fixme_count = len(FIXME_RE.findall(content))
                    module_todo[module] += todo_count
                    module_fixme[module] += fixme_count

                    if _is_test_file(rel):
                        test_files.append(rel)
                        module_tests[module] += 1
                        module_test_nloc[module] += content.count("\n")
                    else:
                        source_files.append(rel)
                        module_sources[module] += 1
                        module_source_nloc[module] += content.count("\n")

            records = 0
            all_modules = set(list(module_sources.keys()) + list(module_tests.keys()))

            for module in all_modules:
                total_src = module_sources.get(module, 0) + module_tests.get(module, 0)
                if total_src == 0:
                    continue
                coverage_pct = round(
                    (module_test_nloc.get(module, 0) / max(module_source_nloc.get(module, 1) + module_test_nloc.get(module, 0), 1)) * 100,
                    1
                )

                for mtype, value in [
                    ("test_coverage_pct", coverage_pct),
                    ("todo_count", module_todo.get(module, 0)),
                    ("fixme_count", module_fixme.get(module, 0)),
                ]:
                    dm = DebtMetric(
                        snapshot_id=self.snapshot_id,
                        module_name=module,
                        metric_type=mtype,
                        metric_value=float(value),
                        threshold_breach=(
                            (mtype == "test_coverage_pct" and value < 60.0)
                        ),
                    )
                    self.db.add(dm)
                    records += 1

            self.db.commit()
            return CollectorResult(
                success=True,
                records_inserted=records,
                metadata={
                    "test_files": len(test_files),
                    "source_files": len(source_files),
                    "total_todos": sum(module_todo.values()),
                    "total_fixmes": sum(module_fixme.values()),
                },
            )
        except Exception as e:
            self.db.rollback()
            return CollectorResult(success=False, errors=[str(e)])
