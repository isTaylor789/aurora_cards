import asyncio

from fastapi import FastAPI, Depends
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from contextlib import asynccontextmanager

from src.conf.routes import register_routers
from src.conf.container import container
from src.conf.db import Base

# forzar carga de entities
import src.entities


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 🔌 Probar conexión
    async with container.engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
        print("✅ DB OK")

    # 🧱 Crear tablas
    async with container.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # 🧵 Arrancar CardScheduler como tarea async en el mismo event loop
    scheduler_task = asyncio.create_task(container.card_scheduler.run())
    print("🧵 CardScheduler iniciado como tarea async")
    print("👷 CardWorker listo — seaweed_fs inyectado desde container")

    yield

    # 🛑 Detener scheduler al apagar
    await container.card_scheduler.stop()
    scheduler_task.cancel()
    try:
        await scheduler_task
    except asyncio.CancelledError:
        pass
    print("🛑 CardScheduler detenido")

    print("🛑 Apagando...")


app = FastAPI(
    title="aurora-cards",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
async def root():
    return {"message": "Hola, FastAPI está vivo 🚀"}


@app.get("/health")
async def health(db: AsyncSession = Depends(container.db_session)):
    await db.execute(text("SELECT 1"))
    return {"status": "ok"}

# routes
register_routers(app)