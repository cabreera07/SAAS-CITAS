# Backend Multi-Tenant Reservas

## 1) Levantar Postgres local

```powershell
docker compose up -d
```

## 2) Configurar variables de entorno

```powershell
Copy-Item .env.example .env
```

## 3) Activar entorno e iniciar API

```powershell
.\.venv\Scripts\Activate.ps1
uvicorn main:app --reload
```

## 4) Abrir panel admin web (sin Swagger)

- Panel: http://127.0.0.1:8000/app
- Login inicial (superadmin):
  - email: admin@saas.local
  - password: Admin123!

## 5) Flujo recomendado en el panel

- Click en "Crear datos demo"
- El panel mostrara el admin de la nueva empresa (email/password)
- Cerrar sesion y entrar con ese admin para validar aislamiento por tenant

## 6) Endpoints de autenticacion

- POST /auth/login
- GET /auth/me
- POST /usuarios/admin-empresa (solo superadmin)

## 7) Nota multi-tenant

- El rol admin_empresa solo puede leer/escribir su propia empresa.
- El rol superadmin puede operar cualquier empresa.
