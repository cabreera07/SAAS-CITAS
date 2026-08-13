from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class EmpresaBase(BaseModel):
    nombre: str = Field(min_length=2, max_length=120)
    zona_horaria: str = Field(min_length=2, max_length=60)


class EmpresaOut(EmpresaBase):
    id: int
    model_config = ConfigDict(from_attributes=True)


class EmpresaCreate(EmpresaBase):
    pass


class EmpleadoBase(BaseModel):
    nombre: str = Field(min_length=2, max_length=120)
    email: EmailStr
    puesto: str = Field(min_length=2, max_length=80)


class EmpleadoOut(EmpleadoBase):
    id: int
    empresa_id: int
    model_config = ConfigDict(from_attributes=True)


class EmpleadoCreate(EmpleadoBase):
    empresa_id: int = Field(gt=0)


class ServicioBase(BaseModel):
    nombre: str = Field(min_length=2, max_length=120)
    precio: Decimal = Field(gt=0)
    duracion: int = Field(gt=0, description="Duracion en minutos")


class ServicioOut(ServicioBase):
    id: int
    empresa_id: int
    model_config = ConfigDict(from_attributes=True)


class ServicioCreate(ServicioBase):
    empresa_id: int = Field(gt=0)


class CitaCreate(BaseModel):
    empleado_id: int = Field(gt=0)
    servicio_id: int = Field(gt=0)
    cliente_nombre: str = Field(min_length=2, max_length=140)
    fecha_hora: datetime
    estado: str = Field(default="pendiente", max_length=30)


class CitaOut(CitaCreate):
    id: int
    empresa_id: int
    model_config = ConfigDict(from_attributes=True)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UsuarioOut(BaseModel):
    id: int
    email: str
    nombre: str
    role: str
    empresa_id: int | None = None
    empleado_id: int | None = None
    model_config = ConfigDict(from_attributes=True)


class UsuarioAdminCreate(BaseModel):
    email: EmailStr
    nombre: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=8, max_length=128)
    empresa_id: int = Field(gt=0)


class SeedCredential(BaseModel):
    rol: str
    email: str
    password: str
    nombre: str


class SeedCompanySummary(BaseModel):
    empresa_id: int
    empresa_nombre: str
    admin: SeedCredential
    empleados: list[SeedCredential]
