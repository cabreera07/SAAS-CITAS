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
