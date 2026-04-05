import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from schema import Base
from config import DB_PATH, RAW_HTML_DIR

os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
os.makedirs(RAW_HTML_DIR, exist_ok=True)

engine = create_engine(f"sqlite:///{DB_PATH}", echo=False)
Session = sessionmaker(bind=engine)


def init_db():
    Base.metadata.create_all(engine)


def reset_db():
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    init_db()
