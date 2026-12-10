"""Models and admin views shared by both examples."""

import enum
import os
import random
from datetime import datetime
from decimal import Decimal

from sqlalchemy import JSON, Column, ForeignKey, Numeric, String, Table, Text, func, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, selectinload

from alchemy_admin import (
    ActionField,
    AuditLogMixin,
    EmptyFilter,
    FileStorage,
    FormField,
    Inline,
    ListColumn,
    ModelView,
    RadioFilter,
    Section,
    SimpleAuth,
    Tab,
    ValidationError,
    action,
    display,
    min_length,
    regex,
    related,
)


class Base(DeclarativeBase):
    pass


product_tags = Table(
    "product_tags",
    Base.metadata,
    Column("product_id", ForeignKey("products.id"), primary_key=True),
    Column("tag_id", ForeignKey("tags.id"), primary_key=True),
)


class Status(enum.Enum):
    DRAFT = "draft"
    ACTIVE = "active"
    ARCHIVED = "archived"


class AdminLog(AuditLogMixin, Base):
    __tablename__ = "admin_log"


class Category(Base):
    __tablename__ = "categories"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    position: Mapped[int] = mapped_column(default=0)
    slug: Mapped[str | None] = mapped_column(String(80))
    color: Mapped[str | None] = mapped_column(String(9))
    products: Mapped[list["Product"]] = relationship(back_populates="category")


class Tag(Base):
    __tablename__ = "tags"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(40), unique=True)


class Product(Base):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text)
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    status: Mapped[Status] = mapped_column(default=Status.DRAFT)
    in_stock: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id"))
    category: Mapped[Category] = relationship(back_populates="products")
    tags: Mapped[list[Tag]] = relationship(secondary=product_tags)
    image: Mapped[str | None] = mapped_column(String(80))
    sku: Mapped[str | None] = mapped_column(String(20))
    rating: Mapped[int] = mapped_column(default=50)
    keywords: Mapped[list | None] = mapped_column(JSON)
    variants: Mapped[list["Variant"]] = relationship(back_populates="product", cascade="all, delete-orphan")


class Variant(Base):
    __tablename__ = "variants"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    product: Mapped[Product] = relationship(back_populates="variants")
    size: Mapped[str] = mapped_column(String(20))
    stock: Mapped[int] = mapped_column(default=0)


class VariantInline(Inline[Variant]):
    relation = Product.variants
    fields_config = [
        FormField(Variant.size, placeholder="S, M, L", validators=[min_length(1)]),
        FormField(Variant.stock, min=0, suffix="pcs"),
    ]


class ProductView(ModelView[Product]):
    category = "Shop"
    icon = "box"
    inlines = [VariantInline]

    # ---- list
    @display("Stock", badge={"in stock": "green", "sold out": "red"})
    def availability(self, obj: Product) -> str:
        return "in stock" if obj.in_stock else "sold out"

    list_display = [
        ListColumn(Product.name, subtitle=Product.sku),
        Product.category,
        ListColumn(Product.price, style="money", suffix=" $"),
        ListColumn(Product.rating, style="progress"),
        Product.status,
        Product.in_stock,
        availability,
        Product.tags,
        Product.created_at,
    ]
    search_fields = [Product.name, Product.sku, Product.description, related(Product.category, Category.name)]
    list_filter = [
        Product.status,
        Product.category,
        Product.tags,
        Product.in_stock,
        Product.price,
        Product.created_at,
        EmptyFilter(Product.description, "Description"),
        RadioFilter(Product.rating, "Rating", choices=[("50", "50"), ("100", "100")]),
    ]
    list_tabs = [
        ("All", None),
        ("Active", lambda stmt: stmt.where(Product.status == Status.ACTIVE)),
        ("Out of stock", lambda stmt: stmt.where(Product.in_stock.is_(False))),
    ]
    list_editable = [Product.price, Product.in_stock]
    bulk_edit_fields = [Product.status, Product.category, Product.in_stock]
    list_details = [Product.description]
    ordering = [Product.created_at.desc()]
    badges = {Product.status: {Status.ACTIVE: "green", Status.DRAFT: "yellow", Status.ARCHIVED: "gray"}}
    can_import = True

    # ---- form
    layout = [
        Tab(
            "General",
            [
                Section("Main", [(Product.name, Product.sku), Product.description, Product.image]),
                Section(
                    "Classification",
                    [(Product.category, Product.tags), Product.keywords],
                    description="Used by the catalogue and search.",
                    collapsible=True,
                ),
            ],
        ),
        Tab(
            "Pricing",
            [
                Section(fields=[(Product.price, Product.status), Product.in_stock, Product.rating, Product.created_at]),
            ],
        ),
    ]
    fields_config = [
        FormField(Product.price, suffix="$", help_text="Price in your currency.", min=0),
        FormField(Product.sku, placeholder="AB-123", validators=[regex(r"[A-Z]{2}-\d+", "format: AB-123")]),
        FormField(Product.keywords, widget="tags"),
        FormField(Product.rating, widget="slider", min=0, max=100, step=5),
        FormField(Product.status, widget="radio"),
    ]
    richtext_fields = [Product.description]
    file_fields = {Product.image: FileStorage("uploads")}
    readonly_fields = [Product.created_at]

    # ---- behaviour
    def nav_badge(self, session: Session, request) -> int | None:
        return session.scalar(select(func.count(Product.id)).where(Product.status == Status.DRAFT)) or None

    def get_query(self, request):
        # Eager-load what the list shows to avoid N+1 queries.
        return select(Product).options(selectinload(Product.category), selectinload(Product.tags))

    def before_save(self, session: Session, obj: Product, data: dict, created: bool, request) -> None:
        if obj.price is not None and obj.price < 0:
            raise ValidationError({"price": "The price cannot be negative."})

    @action("Duplicate", location=("row", "detail"), icon="content_copy")
    def duplicate(self, session: Session, objects: list[Product], request) -> str:
        for item in objects:
            session.add(
                Product(name=f"{item.name} (copy)", price=item.price, category=item.category, tags=list(item.tags))
            )
        return "Duplicated."

    @action("Change price", form=[ActionField("percent", "Percent", kind="number")])
    def change_price(self, session: Session, objects: list[Product], request, data: dict) -> str:
        for item in objects:
            item.price = (item.price * (100 + data["percent"]) / 100).quantize(Decimal("0.01"))
        return f"Updated: {len(objects)}"

    @action("Put all drafts on sale", location="toolbar", confirm="Activate every draft?")
    def activate_drafts(self, session: Session, request) -> str:
        drafts = session.scalars(self.get_query(request).where(Product.status == Status.DRAFT)).all()
        for item in drafts:
            item.status = Status.ACTIVE
        return f"Activated: {len(drafts)}"

    @action("Archive", confirm="Archive the selected products?")
    def archive(self, session: Session, objects: list[Product], request) -> str:
        for product in objects:
            product.status = Status.ARCHIVED
        return f"Archived: {len(objects)}"


class CategoryView(ModelView[Category]):
    category = "Shop"
    name_plural = "Categories"
    icon = "folder"
    list_display = [Category.name, ListColumn(Category.slug, style="code"), ListColumn(Category.color, style="color")]
    ordering_field = Category.position
    layout = [(Category.name, Category.slug), Category.color]
    fields_config = [
        FormField(Category.slug, slug_from=Category.name),
        FormField(Category.color, widget="color"),
    ]


class TagView(ModelView[Tag]):
    category = "Shop"
    icon = "tag"


def dashboard(session: Session, request) -> dict:
    by_category = session.execute(
        select(Category.name, func.count(Product.id)).outerjoin(Product).group_by(Category.name)
    ).all()
    revenue = session.scalar(select(func.sum(Product.price)).where(Product.status == Status.ACTIVE))
    return {
        "stats": [("Active catalogue value", f"{revenue or 0:,.2f}")],
        "charts": [
            ("Products by category", [(name, count) for name, count in by_category]),
            {
                "title": "Catalogue by status",
                "type": "doughnut",
                "labels": [s.value for s in Status],
                "datasets": [
                    {
                        "data": [
                            session.scalar(select(func.count(Product.id)).where(Product.status == s)) for s in Status
                        ]
                    }
                ],
            },
        ],
    }


def admin_options() -> dict:
    password = os.environ.get("ADMIN_PASSWORD")
    options = {
        "title": "Shop admin",
        "dashboard": dashboard,
        "audit_model": AdminLog,
        "language": os.environ.get("ADMIN_LANG", "en"),
        "secret_key": os.environ.get("ADMIN_SECRET", "dev-only-change-me"),
    }
    if password:
        options["authenticate"] = SimpleAuth("admin", password)
    else:
        options["allow_anonymous"] = True  # local demo only
    return options


def seed(session: Session) -> None:
    if session.scalar(select(func.count(Category.id))):
        return
    categories = [
        Category(name=n, slug=n.lower(), color=c)
        for n, c in (("Books", "#7c3aed"), ("Electronics", "#2563eb"), ("Garden", "#16a34a"), ("Toys", "#ea580c"))
    ]
    tags = [Tag(name=n) for n in ("new", "sale", "popular")]
    session.add_all([*categories, *tags])
    rng = random.Random(1)
    for i in range(1, 61):
        session.add(
            Product(
                name=f"Product {i:02d}",
                price=Decimal(rng.randint(100, 9999)) / 100,
                status=rng.choice(list(Status)),
                in_stock=rng.random() > 0.3,
                sku=f"PR-{i:03d}",
                rating=rng.randrange(20, 101, 5),
                category=rng.choice(categories),
                tags=rng.sample(tags, rng.randint(0, 2)),
            )
        )
