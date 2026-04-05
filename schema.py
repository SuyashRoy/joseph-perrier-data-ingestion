from sqlalchemy import (
    Column,
    Integer,
    Float,
    Boolean,
    String,
    Text,
    DateTime,
    ForeignKey,
    CheckConstraint,
    func,
)
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


class Winery(Base):
    __tablename__ = "winery"

    id = Column(Integer, primary_key=True)
    name = Column(Text, nullable=False)
    slug = Column(Text, unique=True)
    description = Column(Text)
    founded_year = Column(Integer)
    country = Column(Text)
    region = Column(Text)
    appellation = Column(Text)
    vineyard_hectares = Column(Float)
    vineyard_villages_json = Column(Text)
    winery_grape_varieties_json = Column(Text)
    certifications_json = Column(Text)
    sustainability_notes = Column(Text)
    terroir_description = Column(Text)
    website_url = Column(Text)
    source_url = Column(Text)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    products = relationship("ProductCuvee", back_populates="winery")

    def __repr__(self):
        return f"<Winery(id={self.id}, name='{self.name}')>"


class ProductCuvee(Base):
    __tablename__ = "product_cuvee"

    id = Column(Integer, primary_key=True)
    winery_id = Column(Integer, ForeignKey("winery.id"), nullable=False)
    name = Column(Text, nullable=False)
    subtitle = Column(Text)
    collection = Column(Text)
    category = Column(Text)
    vintage = Column(Integer)
    is_vintage = Column(Boolean, default=False)
    blend = Column(Text)
    dosage = Column(Text)
    grape_varieties = Column(Text)
    reserve_wine_pct = Column(Text)
    aging_duration = Column(Text)
    alcohol_pct = Column(Float)
    description = Column(Text)
    tasting_eye = Column(Text)
    tasting_nose = Column(Text)
    tasting_palate = Column(Text)
    food_pairing = Column(Text)
    awards_json = Column(Text)
    price_eur = Column(Float)
    bottle_sizes_json = Column(Text)
    source_url = Column(Text)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    winery = relationship("Winery", back_populates="products")

    def __repr__(self):
        return f"<ProductCuvee(id={self.id}, name='{self.name}')>"


class Media(Base):
    __tablename__ = "media"

    id = Column(Integer, primary_key=True)
    entity_type = Column(
        Text,
        CheckConstraint("entity_type IN ('winery', 'product')"),
        nullable=False,
    )
    entity_id = Column(Integer, nullable=False)
    media_type = Column(
        Text,
        CheckConstraint("media_type IN ('image', 'video')"),
        nullable=False,
    )
    url = Column(Text, nullable=False)
    alt_text = Column(Text)
    caption = Column(Text)
    source_page_url = Column(Text)
    sort_order = Column(Integer, default=0)
    width = Column(Integer)
    height = Column(Integer)
    created_at = Column(DateTime, server_default=func.now())

    def __repr__(self):
        return f"<Media(id={self.id}, type='{self.media_type}', entity='{self.entity_type}:{self.entity_id}')>"


class SourcePage(Base):
    __tablename__ = "source_page"

    id = Column(Integer, primary_key=True)
    url = Column(Text, unique=True, nullable=False)
    page_type = Column(
        Text,
        CheckConstraint(
            "page_type IN ('home','about','collection','product','blog','visit','shop','other')"
        ),
    )
    title = Column(Text)
    status_code = Column(Integer)
    fetched_at = Column(DateTime)
    raw_html_path = Column(Text)
    content_hash = Column(Text)

    def __repr__(self):
        return f"<SourcePage(id={self.id}, url='{self.url}', type='{self.page_type}')>"