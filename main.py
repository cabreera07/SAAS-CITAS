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
from sqlalchemy import create_engine, inspect, select, text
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
    SeedCompanySummary,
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
    apply_manual_migrations()
    db = SessionLocal()
    try:
        ensure_superadmin(db)
    finally:
        db.close()


def apply_manual_migrations() -> None:
    with engine.begin() as conn:
        inspector = inspect(conn)
        table_names = set(inspector.get_table_names())

        if "usuarios" in table_names:
            user_columns = {c["name"] for c in inspector.get_columns("usuarios")}
            if "empleado_id" not in user_columns:
                conn.execute(text("ALTER TABLE usuarios ADD COLUMN empleado_id INTEGER"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_usuarios_empleado_id ON usuarios (empleado_id)"))
                conn.execute(
                    text(
                        """
                        DO $$
                        BEGIN
                            IF NOT EXISTS (
                                SELECT 1
                                FROM pg_constraint
                                WHERE conname = 'usuarios_empleado_id_fkey'
                            ) THEN
                                ALTER TABLE usuarios
                                ADD CONSTRAINT usuarios_empleado_id_fkey
                                FOREIGN KEY (empleado_id) REFERENCES empleados (id) ON DELETE SET NULL;
                            END IF;
                        END $$;
                        """
                    )
                )

        if "empleados" in table_names:
            employee_columns = {c["name"] for c in inspector.get_columns("empleados")}
            if "puesto" not in employee_columns:
                conn.execute(text("ALTER TABLE empleados ADD COLUMN puesto VARCHAR(80) DEFAULT 'Profesional'"))
                conn.execute(text("UPDATE empleados SET puesto = 'Profesional' WHERE puesto IS NULL"))
                conn.execute(text("ALTER TABLE empleados ALTER COLUMN puesto SET NOT NULL"))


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
        "empleado_id": user.empleado_id,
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

    if current_user.role == "empleado":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Un empleado no puede crear o modificar recursos")

    if current_user.empresa_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Usuario sin empresa asignada")

    if payload_empresa_id != current_user.empresa_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="No puedes escribir en otra empresa")
    return current_user.empresa_id


def require_admin_or_superadmin(current_user: Usuario) -> None:
    if current_user.role not in {"superadmin", "admin_empresa"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Requiere rol administrador")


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
        empleado_id=None,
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
        empleado_id=None,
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
    require_admin_or_superadmin(current_user)
    target_empresa_id = resolve_target_empresa_for_write(current_user, payload.empresa_id)
    empresa = db.get(Empresa, target_empresa_id)
    if empresa is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Empresa no encontrada")

    empleado = Empleado(
        empresa_id=target_empresa_id,
        nombre=payload.nombre,
        email=str(payload.email),
        puesto=payload.puesto,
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
    require_admin_or_superadmin(current_user)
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
    if current_user.role == "empleado":
        if current_user.empleado_id is None:
            return []
        empleado = db.get(Empleado, current_user.empleado_id)
        return [empleado] if empleado and empleado.empresa_id == current_user.empresa_id else []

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
    if current_user.role == "empleado":
        if current_user.empresa_id is None or current_user.empleado_id is None:
            return []
        return list(
            db.scalars(
                select(Cita)
                .where(
                    Cita.empresa_id == current_user.empresa_id,
                    Cita.empleado_id == current_user.empleado_id,
                )
                .order_by(Cita.id.asc())
            ).all()
        )

    target_empresa_id = resolve_empresa_id_for_user(current_user, x_empresa_id)
    return list(
        db.scalars(
            select(Cita)
            .where(Cita.empresa_id == target_empresa_id)
            .order_by(Cita.id.asc())
        ).all()
    )


@app.post("/demo/reset-realistic", response_model=list[SeedCompanySummary], status_code=status.HTTP_201_CREATED)
def reset_realistic_data(
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user),
) -> list[dict]:
    if current_user.role != "superadmin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Requiere rol superadmin")

    # Wipe tenant data in a single session/transaction to avoid lock waits.
    db.execute(text("DELETE FROM citas"))
    db.execute(text("DELETE FROM usuarios WHERE role <> 'superadmin'"))
    db.execute(text("DELETE FROM servicios"))
    db.execute(text("DELETE FROM empleados"))
    db.execute(text("DELETE FROM empresas"))
    db.execute(text("ALTER SEQUENCE empresas_id_seq RESTART WITH 1"))
    db.execute(text("ALTER SEQUENCE empleados_id_seq RESTART WITH 1"))
    db.execute(text("ALTER SEQUENCE servicios_id_seq RESTART WITH 1"))
    db.execute(text("ALTER SEQUENCE citas_id_seq RESTART WITH 1"))
    db.execute(text("SELECT setval('usuarios_id_seq', COALESCE((SELECT MAX(id) FROM usuarios), 1))"))
    db.commit()

    try:

        seed_blueprint = [
            {
                "empresa": {"nombre": "Clinica Santa Lucia", "zona_horaria": "America/Mexico_City"},
                "admin": {"nombre": "Laura Mendoza", "email": "admin@santalucia.mx", "password": "SantaLucia2026!"},
                "empleados": [
                    {"nombre": "Dr. Mateo Ruiz", "email": "mateo.ruiz@santalucia.mx", "puesto": "Medico General", "password": "Mateo2026!"},
                    {"nombre": "Paola Jimenez", "email": "paola.jimenez@santalucia.mx", "puesto": "Recepcionista", "password": "Paola2026!"},
                    {"nombre": "Nora Vidal", "email": "nora.vidal@santalucia.mx", "puesto": "Enfermera", "password": "Nora2026!"},
                ],
                "servicios": [
                    {"nombre": "Consulta General", "precio": 450, "duracion": 30},
                    {"nombre": "Control Prenatal", "precio": 680, "duracion": 45},
                ],
                "clientes": ["Ana Torres", "Luis Ortega", "Marina Solis"],
            },
            {
                "empresa": {"nombre": "Dental Nova", "zona_horaria": "America/Bogota"},
                "admin": {"nombre": "Camilo Perez", "email": "admin@dentalnova.co", "password": "DentalNova2026!"},
                "empleados": [
                    {"nombre": "Dra. Sofia Rojas", "email": "sofia.rojas@dentalnova.co", "puesto": "Odontologa", "password": "Sofia2026!"},
                    {"nombre": "Andres Calle", "email": "andres.calle@dentalnova.co", "puesto": "Higienista Dental", "password": "Andres2026!"},
                    {"nombre": "Valentina Melo", "email": "valentina.melo@dentalnova.co", "puesto": "Asistente Clinica", "password": "Valentina2026!"},
                ],
                "servicios": [
                    {"nombre": "Limpieza Dental", "precio": 180, "duracion": 40},
                    {"nombre": "Ortodoncia Control", "precio": 240, "duracion": 30},
                ],
                "clientes": ["Julian Mora", "Catalina Rios", "Sara Amaya"],
            },
            {
                "empresa": {"nombre": "Centro Fisio Norte", "zona_horaria": "America/Lima"},
                "admin": {"nombre": "Diego Alvarado", "email": "admin@fisionorte.pe", "password": "FisioNorte2026!"},
                "empleados": [
                    {"nombre": "Karen Salinas", "email": "karen.salinas@fisionorte.pe", "puesto": "Fisioterapeuta", "password": "Karen2026!"},
                    {"nombre": "Erick Ponce", "email": "erick.ponce@fisionorte.pe", "puesto": "Terapeuta Deportivo", "password": "Erick2026!"},
                    {"nombre": "Lucia Gamarra", "email": "lucia.gamarra@fisionorte.pe", "puesto": "Recepcionista", "password": "Lucia2026!"},
                ],
                "servicios": [
                    {"nombre": "Evaluacion Funcional", "precio": 220, "duracion": 50},
                    {"nombre": "Terapia Postural", "precio": 160, "duracion": 35},
                ],
                "clientes": ["Pedro Quispe", "Daniela Pardo", "Rosa Huaman"],
            },
        ]

        summaries: list[dict] = []
        now = datetime.now(timezone.utc)

        for idx, config in enumerate(seed_blueprint):
            empresa = Empresa(**config["empresa"])
            db.add(empresa)
            db.flush()

            admin_cfg = config["admin"]
            admin_user = Usuario(
                email=admin_cfg["email"],
                nombre=admin_cfg["nombre"],
                hashed_password=hash_password(admin_cfg["password"]),
                role="admin_empresa",
                empresa_id=empresa.id,
                empleado_id=None,
            )
            db.add(admin_user)

            empleados = []
            employee_credentials = []
            for emp_cfg in config["empleados"]:
                emp = Empleado(
                    empresa_id=empresa.id,
                    nombre=emp_cfg["nombre"],
                    email=emp_cfg["email"],
                    puesto=emp_cfg["puesto"],
                )
                db.add(emp)
                db.flush()

                emp_user = Usuario(
                    email=emp_cfg["email"],
                    nombre=emp_cfg["nombre"],
                    hashed_password=hash_password(emp_cfg["password"]),
                    role="empleado",
                    empresa_id=empresa.id,
                    empleado_id=emp.id,
                )
                db.add(emp_user)
                empleados.append(emp)

                employee_credentials.append(
                    {
                        "rol": "empleado",
                        "email": emp_cfg["email"],
                        "password": emp_cfg["password"],
                        "nombre": emp_cfg["nombre"],
                    }
                )

            servicios = []
            for svc_cfg in config["servicios"]:
                svc = Servicio(
                    empresa_id=empresa.id,
                    nombre=svc_cfg["nombre"],
                    precio=svc_cfg["precio"],
                    duracion=svc_cfg["duracion"],
                )
                db.add(svc)
                db.flush()
                servicios.append(svc)

            for cita_idx in range(3):
                cita = Cita(
                    empresa_id=empresa.id,
                    empleado_id=empleados[cita_idx % len(empleados)].id,
                    servicio_id=servicios[cita_idx % len(servicios)].id,
                    cliente_nombre=config["clientes"][cita_idx],
                    fecha_hora=now + timedelta(days=idx + cita_idx + 1, hours=9 + cita_idx),
                    estado="pendiente" if cita_idx < 2 else "confirmada",
                )
                db.add(cita)

            summaries.append(
                {
                    "empresa_id": empresa.id,
                    "empresa_nombre": empresa.nombre,
                    "admin": {
                        "rol": "admin_empresa",
                        "email": admin_cfg["email"],
                        "password": admin_cfg["password"],
                        "nombre": admin_cfg["nombre"],
                    },
                    "empleados": employee_credentials,
                }
            )

        db.commit()
        return summaries
    except Exception:
        db.rollback()
        raise


@app.post("/citas/", response_model=CitaOut, status_code=status.HTTP_201_CREATED)
def crear_cita(
    payload: CitaCreate,
    x_empresa_id: int | None = Header(None, alias="X-Empresa-Id"),
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user),
) -> Cita:
    require_admin_or_superadmin(current_user)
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
