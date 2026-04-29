from fastapi import Depends
from sqlalchemy.orm import Session
from ..database.engine import get_db

DBSession = Depends(get_db)
