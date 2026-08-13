import os
import secrets
from base64 import b64decode, b64encode
from datetime import datetime, timedelta, timezone
from hashlib import pbkdf2_hmac
from hmac import compare_digest
from pathlib import Path

import jwt
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from jwt import InvalidTokenError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from models import Base, Cita, Empleado, Empresa, Servicio, Usuario
from schemas import (
    CitaCreate,
    CitaOut,
    EmpleadoCreate,
    EmpleadoOut,
    EmpresaCreate,
    EmpresaOut,
    ServicioCreate,
    ServicioOut,
    TokenOut,
    UsuarioAdminCreate,
    UsuarioOut,
)

load_dotenv()

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg2://postgres:postgres@localhost:5432/reservas_db",
)

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
BASE_DIR = Path(__file__).resolve().parent
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "720"))
JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "dev-change-this-secret")
JWT_ALGORITHM = os.getenv("JWT_ALGORITHM", "HS256")
SUPERADMIN_EMAIL = os.getenv("SUPERADMIN_EMAIL", "admin@saas.local")
SUPERADMIN_PASSWORD = os.getenv("SUPERADMIN_PASSWORD", "Admin123!")
SUPERADMIN_NOMBRE = os.getenv("SUPERADMIN_NOMBRE", "Super Admin")

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")

app = FastAPI(title="SaaS Reservas Multi-Tenant", version="0.1.0")


@app.on_event("startup")
def on_startup() -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        ensure_superadmin(db)
    finally:
        db.close()


def get_db() -> Session:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def hash_password(raw_password: str) -> str:
    salt = secrets.token_bytes(16)
    derived = pbkdf2_hmac("sha256", raw_password.encode("utf-8"), salt, 200_000)
    return f"pbkdf2_sha256${b64encode(salt).decode()}${b64encode(derived).decode()}"


def verify_password(raw_password: str, hashed_password: str) -> bool:
    try:
        algorithm, salt_b64, hash_b64 = hashed_password.split("$", 2)
        if algorithm != "pbkdf2_sha256":
            return False
        salt = b64decode(salt_b64.encode())
        expected_hash = b64decode(hash_b64.encode())
        derived = pbkdf2_hmac("sha256", raw_password.encode("utf-8"), salt, 200_000)
        return compare_digest(derived, expected_hash)
    except (ValueError, TypeError):
        return False


def create_access_token(user: Usuario) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {
        "sub": user.email,
        "uid": user.id,
        "role": user.role,
        "empresa_id": user.empresa_id,
        "exp": expire,
    }
    return jwt.encode(payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)


def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> Usuario:
    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Token invalido o expirado",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM])
        email = payload.get("sub")
        if not email:
            raise credentials_error
    except InvalidTokenError as exc:
        raise credentials_error from exc

    user = db.scalar(select(Usuario).where(Usuario.email == email))
    if user is None:
        raise credentials_error
    return user


def get_superadmin(current_user: Usuario = Depends(get_current_user)) -> Usuario:
    if current_user.role != "superadmin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Requiere rol superadmin")
    return current_user


def resolve_empresa_id_for_user(
    current_user: Usuario,
    x_empresa_id: int | None = None,
) -> int:
    if current_user.role == "superadmin":
        if x_empresa_id is None or x_empresa_id <= 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="X-Empresa-Id es obligatorio para superadmin",
            )
        return x_empresa_id

    if current_user.empresa_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Usuario sin empresa asignada")
    return current_user.empresa_id


def resolve_target_empresa_for_write(current_user: Usuario, payload_empresa_id: int) -> int:
    if current_user.role == "superadmin":
        return payload_empresa_id

    if current_user.empresa_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Usuario sin empresa asignada")

    if payload_empresa_id != current_user.empresa_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="No puedes escribir en otra empresa")
    return current_user.empresa_id


def ensure_superadmin(db: Session) -> None:
    existing = db.scalar(select(Usuario).where(Usuario.role == "superadmin"))
    if existing is not None:
        return

    admin = Usuario(
        email=SUPERADMIN_EMAIL,
        nombre=SUPERADMIN_NOMBRE,
        hashed_password=hash_password(SUPERADMIN_PASSWORD),
        role="superadmin",
        empresa_id=None,
    )
    db.add(admin)
    db.commit()


@app.get("/health")
def healthcheck() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/")
def root() -> RedirectResponse:
    return RedirectResponse(url="/app", status_code=status.HTTP_307_TEMPORARY_REDIRECT)


@app.get("/app", include_in_schema=False)
def app_ui() -> FileResponse:
    return FileResponse(BASE_DIR / "ui" / "index.html")


@app.post("/auth/login", response_model=TokenOut)
def login(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)) -> TokenOut:
    user = db.scalar(select(Usuario).where(Usuario.email == form_data.username))
    if user is None or not verify_password(form_data.password, user.hashed_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Credenciales invalidas")
    return TokenOut(access_token=create_access_token(user))


@app.get("/auth/me", response_model=UsuarioOut)
def auth_me(current_user: Usuario = Depends(get_current_user)) -> Usuario:
    return current_user


@app.post("/usuarios/admin-empresa", response_model=UsuarioOut, status_code=status.HTTP_201_CREATED)
def crear_usuario_admin_empresa(
    payload: UsuarioAdminCreate,
    db: Session = Depends(get_db),
    _: Usuario = Depends(get_superadmin),
) -> Usuario:
    empresa = db.get(Empresa, payload.empresa_id)
    if empresa is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Empresa no encontrada")

    existing = db.scalar(select(Usuario).where(Usuario.email == payload.email))
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ese email ya esta registrado")

    user = Usuario(
        email=str(payload.email),
        nombre=payload.nombre,
        hashed_password=hash_password(payload.password),
        role="admin_empresa",
        empresa_id=payload.empresa_id,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@app.post("/empresas/", response_model=EmpresaOut, status_code=status.HTTP_201_CREATED)
def crear_empresa(
    payload: EmpresaCreate,
    db: Session = Depends(get_db),
    _: Usuario = Depends(get_superadmin),
) -> Empresa:
    empresa = Empresa(nombre=payload.nombre, zona_horaria=payload.zona_horaria)
    db.add(empresa)
    db.commit()
    db.refresh(empresa)
    return empresa


@app.post("/empleados/", response_model=EmpleadoOut, status_code=status.HTTP_201_CREATED)
def crear_empleado(
    payload: EmpleadoCreate,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user),
) -> Empleado:
    target_empresa_id = resolve_target_empresa_for_write(current_user, payload.empresa_id)
    empresa = db.get(Empresa, target_empresa_id)
    if empresa is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Empresa no encontrada")

    empleado = Empleado(
        empresa_id=target_empresa_id,
        nombre=payload.nombre,
        email=str(payload.email),
    )
    db.add(empleado)
    db.commit()
    db.refresh(empleado)
    return empleado


@app.post("/servicios/", response_model=ServicioOut, status_code=status.HTTP_201_CREATED)
def crear_servicio(
    payload: ServicioCreate,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user),
) -> Servicio:
    target_empresa_id = resolve_target_empresa_for_write(current_user, payload.empresa_id)
    empresa = db.get(Empresa, target_empresa_id)
    if empresa is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Empresa no encontrada")

    servicio = Servicio(
        empresa_id=target_empresa_id,
        nombre=payload.nombre,
        precio=payload.precio,
        duracion=payload.duracion,
    )
    db.add(servicio)
    db.commit()
    db.refresh(servicio)
    return servicio


@app.get("/empresas/", response_model=list[EmpresaOut])
def listar_empresas(
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user),
) -> list[Empresa]:
    if current_user.role == "superadmin":
        return list(db.scalars(select(Empresa).order_by(Empresa.id.asc())).all())

    if current_user.empresa_id is None:
        return []

    empresa = db.get(Empresa, current_user.empresa_id)
    return [empresa] if empresa else []


@app.get("/empleados/", response_model=list[EmpleadoOut])
def listar_empleados(
    empresa_id: int | None = None,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user),
) -> list[Empleado]:
    target_empresa_id = resolve_empresa_id_for_user(current_user, empresa_id)
    return list(
        db.scalars(
            select(Empleado)
            .where(Empleado.empresa_id == target_empresa_id)
            .order_by(Empleado.id.asc())
        ).all()
    )


@app.get("/servicios/", response_model=list[ServicioOut])
def listar_servicios(
    empresa_id: int | None = None,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user),
) -> list[Servicio]:
    target_empresa_id = resolve_empresa_id_for_user(current_user, empresa_id)
    return list(
        db.scalars(
            select(Servicio)
            .where(Servicio.empresa_id == target_empresa_id)
            .order_by(Servicio.id.asc())
        ).all()
    )


@app.get("/citas/", response_model=list[CitaOut])
def listar_citas(
    x_empresa_id: int | None = Header(None, alias="X-Empresa-Id"),
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user),
) -> list[Cita]:
    target_empresa_id = resolve_empresa_id_for_user(current_user, x_empresa_id)
    return list(
        db.scalars(
            select(Cita)
            .where(Cita.empresa_id == target_empresa_id)
            .order_by(Cita.id.asc())
        ).all()
    )


@app.post("/demo/bootstrap", status_code=status.HTTP_201_CREATED)
def demo_bootstrap(
    db: Session = Depends(get_db),
    _: Usuario = Depends(get_superadmin),
) -> dict[str, int | str]:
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

    demo_admin_password = "Admin123!"
    demo_admin = Usuario(
        email=f"admin{empresa.id}@demo.com",
        nombre=f"Admin Empresa {empresa.id}",
        hashed_password=hash_password(demo_admin_password),
        role="admin_empresa",
        empresa_id=empresa.id,
    )
    db.add(demo_admin)

    db.commit()
    db.refresh(cita)
    db.refresh(demo_admin)

    return {
        "message": "Datos demo creados",
        "empresa_id": empresa.id,
        "empleado_id": empleado.id,
        "servicio_id": servicio.id,
        "cita_id": cita.id,
        "admin_email": demo_admin.email,
        "admin_password": demo_admin_password,
    }


@app.post("/citas/", response_model=CitaOut, status_code=status.HTTP_201_CREATED)
def crear_cita(
    payload: CitaCreate,
    x_empresa_id: int | None = Header(None, alias="X-Empresa-Id"),
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user),
) -> Cita:
    empresa_id = resolve_empresa_id_for_user(current_user, x_empresa_id)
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
