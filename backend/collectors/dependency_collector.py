"""Import dependency graph builder."""

import os
import re
from collections import defaultdict
from sqlalchemy.orm import Session

try:
    import networkx as nx
except ImportError:
    nx = None

from .base import BaseCollector, CollectorResult
from ..database.models import Dependency

PYTHON_IMPORT_RE = re.compile(r'^\s*(?:from\s+(\S+)\s+import|import\s+(\S+))', re.MULTILINE)
JS_IMPORT_RE = re.compile(r"""import\s+.*?\s+from\s+['"]([^'"]+)['"]""")
JS_REQUIRE_RE = re.compile(r"""require\s*\(\s*['"]([^'"]+)['"]\s*\)""")
JAVA_IMPORT_RE = re.compile(r'^\s*import\s+(\S+);', re.MULTILINE)
GO_IMPORT_RE = re.compile(r'^\s*"([^"]+)"', re.MULTILINE)


def extract_imports(file_path: str) -> list[str]:
    ext = os.path.splitext(file_path)[1].lower()
    try:
        with open(file_path, errors="ignore") as f:
            content = f.read()
    except Exception:
        return []

    imports = []
    if ext == ".py":
        for m in PYTHON_IMPORT_RE.finditer(content):
            imp = m.group(1) or m.group(2)
            if imp:
                imports.append(imp)
    elif ext in (".js", ".jsx", ".ts", ".tsx"):
        for m in JS_IMPORT_RE.finditer(content):
            imports.append(m.group(1))
        for m in JS_REQUIRE_RE.finditer(content):
            imports.append(m.group(1))
    elif ext == ".java":
        for m in JAVA_IMPORT_RE.finditer(content):
            imports.append(m.group(1))
    elif ext == ".go":
        in_block = False
        for line in content.split("\n"):
            if "import (" in line:
                in_block = True
                continue
            if in_block:
                if ")" in line:
                    in_block = False
                m = GO_IMPORT_RE.match(line.strip())
                if m:
                    imports.append(m.group(1))
    return imports


def resolve_import(import_spec: str, current_file: str) -> str | None:
    ext = os.path.splitext(current_file)[1].lower()
    current_dir = os.path.dirname(current_file)

    if ext == ".py":
        parts = import_spec.split(".")
        try_path = os.path.join(current_dir, *parts) + ".py"
        if os.path.exists(try_path):
            return try_path
        try_path = os.path.join(current_dir, *parts, "__init__.py")
        if os.path.exists(try_path):
            return try_path
    elif ext in (".js", ".jsx", ".ts", ".tsx"):
        if import_spec.startswith("."):
            base = os.path.join(current_dir, import_spec)
            for suff in ["", ".js", ".jsx", ".ts", ".tsx", "/index.js", "/index.ts"]:
                p = base + suff
                if os.path.exists(p):
                    return p
    elif ext == ".java":
        pass
    return None


class DependencyCollector(BaseCollector):
    def __init__(self, db: Session, repository_id: int, repo_path: str, snapshot_id: int):
        super().__init__(db, repository_id, repo_path)
        self.snapshot_id = snapshot_id

    def can_run(self) -> bool:
        return os.path.isdir(self.repo_path)

    def collect(self) -> CollectorResult:
        try:
            source_extensions = {".py", ".js", ".ts", ".jsx", ".tsx", ".java", ".go"}
            edges = []

            for root, dirs, files in os.walk(self.repo_path):
                dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__", "venv", ".git")]
                for fname in files:
                    ext = os.path.splitext(fname)[1].lower()
                    if ext not in source_extensions:
                        continue
                    full_path = os.path.join(root, fname)
                    rel = os.path.relpath(full_path, self.repo_path)
                    imports = extract_imports(full_path)
                    for imp in imports:
                        resolved = resolve_import(imp, full_path)
                        target = os.path.relpath(resolved, self.repo_path) if resolved else imp
                        edges.append((rel, target))

            records = 0
            for src, tgt in edges:
                dep = Dependency(
                    snapshot_id=self.snapshot_id,
                    source_file=src,
                    target_file=tgt,
                    dep_type="import",
                    weight=1,
                )
                self.db.add(dep)
                records += 1

            self.db.commit()
            return CollectorResult(
                success=True,
                records_inserted=records,
                metadata={"edges": records},
            )
        except Exception as e:
            self.db.rollback()
            return CollectorResult(success=False, errors=[str(e)])

    def build_graph(self) -> "nx.DiGraph | None":
        if nx is None:
            return None
        deps = self.db.query(Dependency).filter(Dependency.snapshot_id == self.snapshot_id).all()
        G = nx.DiGraph()
        for d in deps:
            G.add_edge(d.source_file, d.target_file, weight=d.weight)
        return G

    def compute_dependency_metrics(self) -> dict:
        G = self.build_graph()
        if G is None or G.number_of_nodes() == 0:
            return {}

        pagerank = nx.pagerank(G)
        betweenness = nx.betweenness_centrality(G)
        fan_in = {n: G.in_degree(n) for n in G.nodes()}
        fan_out = {n: G.out_degree(n) for n in G.nodes()}

        return {
            "pagerank": pagerank,
            "betweenness": betweenness,
            "fan_in": fan_in,
            "fan_out": fan_out,
        }
