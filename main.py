import os

from fastapi import Depends, FastAPI, Header, HTTPException, status
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from models import Base, Cita, Empleado, Empresa, Servicio
from schemas import CitaCreate, CitaOut

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg2://postgres:postgres@localhost:5432/reservas_db",
)

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

app = FastAPI(title="SaaS Reservas Multi-Tenant", version="0.1.0")


@app.on_event("startup")
def on_startup() -> None:
    Base.metadata.create_all(bind=engine)


def get_db() -> Session:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_empresa_id(x_empresa_id: int = Header(..., alias="X-Empresa-Id")) -> int:
    if x_empresa_id <= 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="X-Empresa-Id invalido")
    return x_empresa_id


@app.get("/health")
def healthcheck() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/citas/", response_model=CitaOut, status_code=status.HTTP_201_CREATED)
def crear_cita(
    payload: CitaCreate,
    empresa_id: int = Depends(get_empresa_id),
    db: Session = Depends(get_db),
) -> Cita:
    empresa = db.get(Empresa, empresa_id)
    if empresa is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Empresa no encontrada")

    empleado = db.scalar(
        select(Empleado).where(
            Empleado.id == payload.empleado_id,
            Empleado.empresa_id == empresa_id,
        )
    )
    if empleado is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Empleado no encontrado para esta empresa",
        )

    servicio = db.scalar(
        select(Servicio).where(
            Servicio.id == payload.servicio_id,
            Servicio.empresa_id == empresa_id,
        )
    )
    if servicio is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Servicio no encontrado para esta empresa",
        )

    cita = Cita(
        empresa_id=empresa_id,
        empleado_id=payload.empleado_id,
        servicio_id=payload.servicio_id,
        cliente_nombre=payload.cliente_nombre,
        fecha_hora=payload.fecha_hora,
        estado=payload.estado,
    )
    db.add(cita)
    db.commit()
    db.refresh(cita)
    return cita
