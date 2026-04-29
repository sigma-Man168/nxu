import os
from pathlib import Path
from sqlalchemy.orm import Session

try:
    import lizard
except ImportError:
    lizard = None

from .base import BaseCollector, CollectorResult
from ..database.models import File, FileComplexity

SOURCE_EXTENSIONS = {".py", ".js", ".ts", ".jsx", ".tsx", ".java", ".go", ".rs", ".c", ".cpp", ".h"}
TEST_FILE_PATTERNS = ("test_", "_test", ".test.", ".spec.", "tests/")


def _is_test_file(file_path: str) -> bool:
    return any(pat in file_path for pat in TEST_FILE_PATTERNS)


def _derive_module(file_path: str, repo_path: str) -> str:
    rel = os.path.relpath(file_path, repo_path)
    parts = Path(rel).parts
    if len(parts) <= 1:
        return "root"
    top = parts[0]
    inner = os.path.join(top, parts[1]) if len(parts) > 2 else top
    return inner


class ComplexityCollector(BaseCollector):
    def __init__(self, db: Session, repository_id: int, repo_path: str, snapshot_id: int):
        super().__init__(db, repository_id, repo_path)
        self.snapshot_id = snapshot_id
        self.extensions = SOURCE_EXTENSIONS

    def can_run(self) -> bool:
        return lizard is not None and os.path.isdir(self.repo_path)

    def collect(self) -> CollectorResult:
        if not self.can_run():
            return CollectorResult(success=False, errors=["lizard not installed or repo not accessible"])

        try:
            files_processed = 0
            funcs_written = 0
            for root, dirs, files in os.walk(self.repo_path):
                dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__", "venv", ".git")]
                for fname in files:
                    ext = os.path.splitext(fname)[1].lower()
                    if ext not in self.extensions:
                        continue
                    full_path = os.path.join(root, fname)
                    module = _derive_module(full_path, self.repo_path)
                    try:
                        analysis = lizard.analyze_file(full_path)
                    except Exception:
                        continue

                    nloc = analysis.nloc
                    total_lines = analysis.nloc + sum(1 for _ in open(full_path, errors="ignore"))
                    file_rec = File(
                        snapshot_id=self.snapshot_id,
                        file_path=os.path.relpath(full_path, self.repo_path),
                        file_type=ext.lstrip("."),
                        module_name=module,
                        nloc=nloc,
                        total_lines=total_lines,
                        is_test_file=_is_test_file(full_path),
                    )
                    self.db.add(file_rec)
                    self.db.flush()
                    files_processed += 1

                    for func in analysis.function_list:
                        fc = FileComplexity(
                            file_id=file_rec.id,
                            function_name=func.name,
                            cyclomatic=round(func.cyclomatic_complexity, 1),
                            nesting_depth=getattr(func, "max_nesting_depth", 0) or 0,
                            token_count=func.token_count,
                            param_count=func.parameter_count,
                            length_lines=func.length,
                            cognitive=getattr(func, "cognitive_complexity", 0) or 0,
                        )
                        self.db.add(fc)
                        funcs_written += 1

            self.db.commit()
            return CollectorResult(
                success=True,
                records_inserted=files_processed + funcs_written,
                metadata={"files": files_processed, "functions": funcs_written},
            )
        except Exception as e:
            self.db.rollback()
            return CollectorResult(success=False, errors=[str(e)])
