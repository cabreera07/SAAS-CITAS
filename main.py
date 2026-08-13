import os
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, status
from dotenv import load_dotenv
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from models import Base, Cita, Empleado, Empresa, Servicio
from schemas import CitaCreate, CitaOut, EmpleadoCreate, EmpleadoOut, EmpresaCreate, EmpresaOut, ServicioCreate, ServicioOut

load_dotenv()

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg2://postgres:postgres@localhost:5432/reservas_db",
)

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
BASE_DIR = Path(__file__).resolve().parent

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


@app.get("/")
def root() -> RedirectResponse:
    return RedirectResponse(url="/app", status_code=status.HTTP_307_TEMPORARY_REDIRECT)


@app.get("/app", include_in_schema=False)
def app_ui() -> FileResponse:
    return FileResponse(BASE_DIR / "ui" / "index.html")


@app.post("/empresas/", response_model=EmpresaOut, status_code=status.HTTP_201_CREATED)
def crear_empresa(payload: EmpresaCreate, db: Session = Depends(get_db)) -> Empresa:
    empresa = Empresa(nombre=payload.nombre, zona_horaria=payload.zona_horaria)
    db.add(empresa)
    db.commit()
    db.refresh(empresa)
    return empresa


@app.post("/empleados/", response_model=EmpleadoOut, status_code=status.HTTP_201_CREATED)
def crear_empleado(payload: EmpleadoCreate, db: Session = Depends(get_db)) -> Empleado:
    empresa = db.get(Empresa, payload.empresa_id)
    if empresa is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Empresa no encontrada")

    empleado = Empleado(
        empresa_id=payload.empresa_id,
        nombre=payload.nombre,
        email=str(payload.email),
    )
    db.add(empleado)
    db.commit()
    db.refresh(empleado)
    return empleado


@app.post("/servicios/", response_model=ServicioOut, status_code=status.HTTP_201_CREATED)
def crear_servicio(payload: ServicioCreate, db: Session = Depends(get_db)) -> Servicio:
    empresa = db.get(Empresa, payload.empresa_id)
    if empresa is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Empresa no encontrada")

    servicio = Servicio(
        empresa_id=payload.empresa_id,
        nombre=payload.nombre,
        precio=payload.precio,
        duracion=payload.duracion,
    )
    db.add(servicio)
    db.commit()
    db.refresh(servicio)
    return servicio


@app.get("/empresas/", response_model=list[EmpresaOut])
def listar_empresas(db: Session = Depends(get_db)) -> list[Empresa]:
    return list(db.scalars(select(Empresa).order_by(Empresa.id.asc())).all())


@app.get("/empleados/", response_model=list[EmpleadoOut])
def listar_empleados(empresa_id: int, db: Session = Depends(get_db)) -> list[Empleado]:
    return list(
        db.scalars(
            select(Empleado)
            .where(Empleado.empresa_id == empresa_id)
            .order_by(Empleado.id.asc())
        ).all()
    )


@app.get("/servicios/", response_model=list[ServicioOut])
def listar_servicios(empresa_id: int, db: Session = Depends(get_db)) -> list[Servicio]:
    return list(
        db.scalars(
            select(Servicio)
            .where(Servicio.empresa_id == empresa_id)
            .order_by(Servicio.id.asc())
        ).all()
    )


@app.get("/citas/", response_model=list[CitaOut])
def listar_citas(
    empresa_id: int = Depends(get_empresa_id),
    db: Session = Depends(get_db),
) -> list[Cita]:
    return list(
        db.scalars(
            select(Cita)
            .where(Cita.empresa_id == empresa_id)
            .order_by(Cita.id.asc())
        ).all()
    )


@app.post("/demo/bootstrap", status_code=status.HTTP_201_CREATED)
def demo_bootstrap(db: Session = Depends(get_db)) -> dict[str, int | str]:
    empresa = Empresa(nombre="Clinica Demo", zona_horaria="America/Mexico_City")
    db.add(empresa)
    db.flush()

    empleado = Empleado(
        empresa_id=empresa.id,
        nombre="Juan Perez",
        email=f"juan{empresa.id}@demo.com",
    )
    servicio = Servicio(
        empresa_id=empresa.id,
        nombre="Consulta General",
        precio=350.00,
        duracion=30,
    )
    db.add(empleado)
    db.add(servicio)
    db.flush()

    cita = Cita(
        empresa_id=empresa.id,
        empleado_id=empleado.id,
        servicio_id=servicio.id,
        cliente_nombre="Maria Lopez",
        fecha_hora=datetime(2026, 8, 12, 18, 0, tzinfo=timezone.utc),
        estado="pendiente",
    )
    db.add(cita)
    db.commit()
    db.refresh(cita)

    return {
        "message": "Datos demo creados",
        "empresa_id": empresa.id,
        "empleado_id": empleado.id,
        "servicio_id": servicio.id,
        "cita_id": cita.id,
    }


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
