"""AST-level duplicate detection using normalized function body hashing."""

import hashlib
import re
import os
from collections import defaultdict
from sqlalchemy.orm import Session

from .base import BaseCollector, CollectorResult
from ..database.models import File, DebtMetric

IDENTIFIER_RE = re.compile(r'\b[a-zA-Z_]\w*\b')
LITERAL_RE = re.compile(r'"[^"]*"|\'[^\']*\'')


def normalize_line(line: str) -> str:
    line = LITERAL_RE.sub("$LIT", line)
    line = IDENTIFIER_RE.sub("$VAR", line)
    line = re.sub(r'\s+', '', line)
    return line


def normalize_block(lines: list[str]) -> str:
    normalized = "\n".join(normalize_line(l) for l in lines)
    return hashlib.sha256(normalized.encode()).hexdigest()


def detect_function_blocks(file_path: str) -> list[dict]:
    """Extract function-like blocks from a file (language-neutral heuristic)."""
    blocks = []
    try:
        with open(file_path, errors="ignore") as f:
            lines = f.readlines()
    except Exception:
        return blocks

    indent_pattern = re.compile(r'^(\s*)(def |function |func |public |private |protected |export )')
    bracket_stack = []
    in_func = False
    func_start = 0
    func_lines = []

    for i, line in enumerate(lines):
        stripped = line.rstrip()
        n_ignore = count_ignore = False
        try:

            if indent_pattern.match(line):
                if func_lines:
                    blocks.append({
                        "start_line": func_start,
                        "end_line": i,
                        "hash": normalize_block(func_lines),
                        "lines": func_lines,
                    })
                func_start = i
                func_lines = [stripped]
                bracket_stack = []
                in_func = True
                continue

            if in_func:
                func_lines.append(stripped)
        except Exception:
            in_func = False

    if func_lines:
        blocks.append({
            "start_line": func_start,
            "end_line": len(lines),
            "hash": normalize_block(func_lines),
            "lines": func_lines,
        })
    return blocks


class DuplicationCollector(BaseCollector):
    def __init__(self, db: Session, repository_id: int, repo_path: str, snapshot_id: int):
        super().__init__(db, repository_id, repo_path)
        self.snapshot_id = snapshot_id
        self.min_lines = 6

    def can_run(self) -> bool:
        return os.path.isdir(self.repo_path)

    def collect(self) -> CollectorResult:
        try:
            hash_groups = defaultdict(list)
            source_extensions = {".py", ".js", ".ts", ".jsx", ".tsx", ".java", ".go"}

            for root, dirs, files in os.walk(self.repo_path):
                dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__", "venv", ".git")]
                for fname in files:
                    ext = os.path.splitext(fname)[1].lower()
                    if ext not in source_extensions:
                        continue
                    full_path = os.path.join(root, fname)
                    blocks = detect_function_blocks(full_path)
                    for block in blocks:
                        if len(block["lines"]) >= self.min_lines:
                            rel = os.path.relpath(full_path, self.repo_path)
                            hash_groups[block["hash"]].append({
                                "file": rel,
                                "start": block["start_line"],
                                "end": block["end_line"],
                            })

            # Compute per-module duplication percentages
            module_dup_lines = defaultdict(int)
            module_total_lines = defaultdict(int)
            files_in_db = self.db.query(File).filter(File.snapshot_id == self.snapshot_id).all()
            file_nloc = {f.file_path: f.nloc for f in files_in_db}

            for file_hash, occurrences in hash_groups.items():
                if len(occurrences) < 2:
                    continue
                for occ in occurrences:
                    dup_lines = occ["end"] - occ["start"]
                    module = os.path.dirname(occ["file"]) or "root"
                    module_dup_lines[module] += dup_lines

            for f_path, nloc in file_nloc.items():
                module = os.path.dirname(f_path) or "root"
                module_total_lines[module] += nloc

            count = 0
            for module in set(list(module_dup_lines.keys()) + list(module_total_lines.keys())):
                dup = module_dup_lines.get(module, 0)
                total = module_total_lines.get(module, 1)
                pct = round(dup / max(total, 1) * 100, 1)
                dm = DebtMetric(
                    snapshot_id=self.snapshot_id,
                    module_name=module,
                    metric_type="duplication_pct",
                    metric_value=min(pct, 100.0),
                    trend="stable",
                    threshold_breach=pct > 20.0,
                )
                self.db.add(dm)
                count += 1

            self.db.commit()
            return CollectorResult(
                success=True,
                records_inserted=count,
                metadata={"duplicate_groups": sum(1 for v in hash_groups.values() if len(v) > 1)},
            )
        except Exception as e:
            self.db.rollback()
            return CollectorResult(success=False, errors=[str(e)])
