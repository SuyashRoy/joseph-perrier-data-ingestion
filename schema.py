from sqlalchemy import (
    Column,
    Integer,
    String,
    Text,
    DateTime,
    func
)
from sqlalchemy.orm import declarative_base # type: ignore

Base = declarative_base()

class Winery(Base):
    __tablename__ = "winery"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False, index=True)
    slug = Column(String(255), unique=True, nullable=True)
    description = Column(Text, nullable=True)
    founded_year = Column(Integer, nullable=True)
    country = Column(String(100), nullable=True)
    region = Column(String(100), nullable=True)
    appellation = Column(String(100), nullable=True)
    website_url = Column(String(500), nullable=True)
    source_url = Column(String(500), nullable=False, unique=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    def __repr__(self):
        return f"<Winery(id={self.id}, name='{self.name}')>"

# class ProductRecord(BaseModel):
#     winery_name: str
#     name: str
#     subtitle: Optional[str] = None
#     collection: Optional[str] = None
#     category: Optional[str] = None
#     vintage: Optional[int] = None
#     is_vintage: Optional[bool] = None
#     blend: Optional[str] = None
#     dosage: Optional[str] = None
#     grape_varieties: Optional[str] = None
#     reserve_wine_pct: Optional[str] = None
#     aging_duration: Optional[str] = None
#     alcohol_pct: Optional[float] = None
#     description: Optional[str] = None
#     tasting_eyes: Optional[str] = None
#     tasting_nose: Optional[str] = None
#     tasting_palate: Optional[str] = None
#     food_pairing: Optional[str] = None
#     awards_json: Optional[str] = None
#     price: Optional[float] = None
#     bottle_size_json: Optional[int] = None
#     source_url: str
#     created_at: str
#     updated_at: str

# class MediaRecord(BaseModel):
#     entity_type: Literal["winery", "product"]
#     entity_name: str
#     media_type: Literal["image", "video"]
#     url: str
#     source_page_url: str