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

## 4) Probar en Swagger

- Abrir: http://127.0.0.1:8000/docs
- Orden sugerido para pruebas:
  - POST /empresas/
  - POST /empleados/
  - POST /servicios/
  - POST /citas/ (en header enviar X-Empresa-Id)
