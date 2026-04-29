import re
import os
from datetime import datetime, timedelta
from collections import defaultdict
import git
from sqlalchemy.orm import Session

from .base import BaseCollector, CollectorResult
from ..database.models import GitCommit, FileChange, Defect, Author

# Bug-fix detection regex patterns
BUG_FIX_PRIMARY = re.compile(
    r'\b(fix(es|ed)?|bug|hotfix|patch|resolve[sd]?|close[sd]?\s+#?\d+)\b',
    re.IGNORECASE
)
BUG_FIX_SECONDARY = re.compile(
    r'\b(issue\s+#?\d+|defect|crash|error|correct(ed|ion)?)\b',
    re.IGNORECASE
)
BUG_FIX_EXCLUSION = re.compile(
    r'\b(feature|add(ed|ing)?|implement|refactor|doc(s|umentation)?|chore|style|test)\b',
    re.IGNORECASE
)

BUG_FIX_PATTERNS = [
    # (pattern, min confidence)
    (re.compile(r'\bfix(es|ed)?\b', re.I), 0.9),
    (re.compile(r'\bbug\b', re.I), 0.85),
    (re.compile(r'\bhotfix\b', re.I), 0.95),
    (re.compile(r'\bpatch\b', re.I), 0.6),
    (re.compile(r'\bresolve[sd]?\b', re.I), 0.7),
    (re.compile(r'\bclose[sd]?\s+#?\d+', re.I), 0.75),
    (re.compile(r'\bissue\s+#?\d+', re.I), 0.5),
    (re.compile(r'\bdefect\b', re.I), 0.8),
    (re.compile(r'\bcrash\b', re.I), 0.7),
]


def detect_bug_fix(message: str) -> bool:
    primary = bool(BUG_FIX_PRIMARY.search(message))
    secondary = False
    if not primary:
        secondary = bool(BUG_FIX_SECONDARY.search(message))
    exclusion = bool(BUG_FIX_EXCLUSION.search(message))
    return (primary or secondary) and not exclusion


def detect_bug_fix_confidence(message: str) -> float:
    scores = []
    for pattern, confidence in BUG_FIX_PATTERNS:
        if pattern.search(message):
            scores.append(confidence)
    if not scores:
        return 0.0
    if BUG_FIX_EXCLUSION.search(message):
        return max(scores) * 0.3
    return max(scores)


class GitHistoryCollector(BaseCollector):
    def __init__(self, db: Session, repository_id: int, repo_path: str, since: datetime | None = None):
        super().__init__(db, repository_id, repo_path)
        self.since = since

    def can_run(self) -> bool:
        return os.path.isdir(os.path.join(self.repo_path, ".git"))

    def collect(self) -> CollectorResult:
        try:
            repo = git.Repo(self.repo_path)
            commits_collected = self._collect_commits(repo)
            authors = self._collect_authors(repo)
            return CollectorResult(
                success=True,
                records_inserted=commits_collected + authors,
                metadata={"commits": commits_collected, "authors": authors}
            )
        except Exception as e:
            return CollectorResult(success=False, errors=[str(e)])

    def _collect_commits(self, repo: git.Repo) -> int:
        kwargs = {}
        if self.since:
            kwargs["since"] = self.since.strftime("%Y-%m-%d")
        try:
            commits = list(repo.iter_commits(**kwargs))
        except Exception:
            commits = list(repo.iter_commits())

        count = 0
        existing_hashes = set(
            c[0] for c in self.db.query(GitCommit.commit_hash)
            .filter(GitCommit.repository_id == self.repository_id).all()
        )

        for c in commits:
            if c.hexsha in existing_hashes:
                continue
            insertions, deletions = 0, 0
            files_changed = 0
            try:
                stats = c.stats
                insertions = stats.total.get("insertions", 0)
                deletions = stats.total.get("deletions", 0)
                files_changed = stats.total.get("files", 0)
            except Exception:
                pass

            is_bug = detect_bug_fix(c.message)

            commit = GitCommit(
                repository_id=self.repository_id,
                commit_hash=c.hexsha,
                author_name=c.author.name or "unknown",
                author_email=c.author.email or "unknown",
                commit_date=datetime.fromtimestamp(c.committed_date),
                message=c.message.strip(),
                insertions=insertions,
                deletions=deletions,
                files_changed=files_changed,
                is_bug_fix=is_bug,
            )
            self.db.add(commit)
            self.db.flush()

            # File changes
            if hasattr(c, "stats"):
                try:
                    for file_path, stat in c.stats.files.items():
                        chg = FileChange(
                            commit_id=commit.id,
                            file_path=file_path,
                            change_type=stat.get("change_type", "modified"),
                            insertions=stat.get("insertions", 0),
                            deletions=stat.get("deletions", 0),
                        )
                        self.db.add(chg)
                except Exception:
                    pass

            # Defect from bug fixes
            if is_bug:
                try:
                    for file_path in c.stats.files.keys():
                        defect = Defect(
                            repository_id=self.repository_id,
                            commit_id=commit.id,
                            file_path=file_path,
                            severity="unknown",
                            fix_date=datetime.fromtimestamp(c.committed_date),
                        )
                        self.db.add(defect)
                except Exception:
                    pass

            count += 1

        self.db.commit()
        return count

    def _collect_authors(self, repo: git.Repo) -> int:
        contribs = defaultdict(lambda: {"count": 0, "first": None, "last": None, "modules": defaultdict(int)})
        try:
            for c in repo.iter_commits():
                email = c.author.email or "unknown"
                d = datetime.fromtimestamp(c.committed_date)
                contribs[email]["count"] += 1
                if contribs[email]["first"] is None or d < contribs[email]["first"]:
                    contribs[email]["first"] = d
                if contribs[email]["last"] is None or d > contribs[email]["last"]:
                    contribs[email]["last"] = d
        except Exception:
            pass

        count = 0
        existing = set(
            a.author_email for a in self.db.query(Author).filter(
                Author.repository_id == self.repository_id
            ).all()
        )

        for email, data in contribs.items():
            if email in existing:
                continue
            name = email.split("@")[0]
            modules_sorted = sorted(data["modules"].items(), key=lambda x: x[1], reverse=True)
            author = Author(
                repository_id=self.repository_id,
                author_name=name,
                author_email=email,
                commit_count=data["count"],
                first_commit=data["first"],
                last_commit=data["last"],
                primary_modules=[m[0] for m in modules_sorted[:5]],
            )
            self.db.add(author)
            count += 1

        self.db.commit()
        return count
