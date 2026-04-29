from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from sqlalchemy.orm import Session


@dataclass
class CollectorResult:
    success: bool
    records_inserted: int = 0
    errors: list[str] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)


class BaseCollector(ABC):
    def __init__(self, db: Session, repository_id: int, repo_path: str):
        self.db = db
        self.repository_id = repository_id
        self.repo_path = repo_path

    @abstractmethod
    def collect(self) -> CollectorResult:
        ...

    @abstractmethod
    def can_run(self) -> bool:
        ...
