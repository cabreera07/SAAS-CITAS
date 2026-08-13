from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, Numeric, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Empresa(Base):
    __tablename__ = "empresas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    nombre: Mapped[str] = mapped_column(String(120), nullable=False)
    zona_horaria: Mapped[str] = mapped_column(String(60), nullable=False, default="UTC")

    empleados: Mapped[list["Empleado"]] = relationship(back_populates="empresa", cascade="all, delete-orphan")
    servicios: Mapped[list["Servicio"]] = relationship(back_populates="empresa", cascade="all, delete-orphan")
    citas: Mapped[list["Cita"]] = relationship(back_populates="empresa", cascade="all, delete-orphan")
    usuarios: Mapped[list["Usuario"]] = relationship(back_populates="empresa")


class Empleado(Base):
    __tablename__ = "empleados"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    empresa_id: Mapped[int] = mapped_column(ForeignKey("empresas.id", ondelete="CASCADE"), index=True)
    nombre: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    puesto: Mapped[str] = mapped_column(String(80), nullable=False, default="Profesional")

    empresa: Mapped["Empresa"] = relationship(back_populates="empleados")
    citas: Mapped[list["Cita"]] = relationship(back_populates="empleado")
    usuarios: Mapped[list["Usuario"]] = relationship(back_populates="empleado")


class Servicio(Base):
    __tablename__ = "servicios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    empresa_id: Mapped[int] = mapped_column(ForeignKey("empresas.id", ondelete="CASCADE"), index=True)
    nombre: Mapped[str] = mapped_column(String(120), nullable=False)
    precio: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False)
    duracion: Mapped[int] = mapped_column(Integer, nullable=False)

    empresa: Mapped["Empresa"] = relationship(back_populates="servicios")
    citas: Mapped[list["Cita"]] = relationship(back_populates="servicio")


class Cita(Base):
    __tablename__ = "citas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    empresa_id: Mapped[int] = mapped_column(ForeignKey("empresas.id", ondelete="CASCADE"), index=True)
    empleado_id: Mapped[int] = mapped_column(ForeignKey("empleados.id", ondelete="RESTRICT"), index=True)
    servicio_id: Mapped[int] = mapped_column(ForeignKey("servicios.id", ondelete="RESTRICT"), index=True)
    cliente_nombre: Mapped[str] = mapped_column(String(140), nullable=False)
    fecha_hora: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    estado: Mapped[str] = mapped_column(String(30), nullable=False, default="pendiente")

    empresa: Mapped["Empresa"] = relationship(back_populates="citas")
    empleado: Mapped["Empleado"] = relationship(back_populates="citas")
    servicio: Mapped["Servicio"] = relationship(back_populates="citas")


class Usuario(Base):
    __tablename__ = "usuarios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    nombre: Mapped[str] = mapped_column(String(120), nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    empresa_id: Mapped[int | None] = mapped_column(
        ForeignKey("empresas.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    empleado_id: Mapped[int | None] = mapped_column(
        ForeignKey("empleados.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    empresa: Mapped["Empresa | None"] = relationship(back_populates="usuarios")
    empleado: Mapped["Empleado | None"] = relationship(back_populates="usuarios")
