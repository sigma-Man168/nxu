from abc import ABC, abstractmethod
from sqlalchemy.orm import Session


class BaseAnalyzer(ABC):
    def __init__(self, db: Session, repository_id: int):
        self.db = db
        self.repository_id = repository_id

    @abstractmethod
    def analyze(self, snapshot_id: int) -> dict:
        ...

    @abstractmethod
    def get_trend(self, window_days: int = 90) -> list[dict]:
        ...
