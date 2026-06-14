import os
from dotenv import load_dotenv

from sqlalchemy.ext.asyncio import AsyncEngine
from src.conf.db import engine, AsyncSessionLocal, get_db
from src.conf.externals import s3_client, redis_client, SEAWEED_S3_BUCKET

# -----------    repositories --------------
from src.repositories.interfaces.Idata_source_repository import IDataSourceRepository
from src.repositories.interfaces.Icard_repository import ICardRepository

# ----------------------
from src.repositories.classes.data_source_repository import DataSourceRepository
from src.repositories.classes.card_repository import CardRepository

# -------------- services --------------
from src.services.classes.data_source_service import DataSourceService

# providers
from src.providers.classes.seaweedFS import SeaweedFS
from src.providers.classes.RedisQueue import RedisQueue
from src.providers.classes.xiaomi_mimo_provider import XiaomiMimoProvider

from src.providers.interfaces.IseaweedFS import ISeaweedFS
from src.providers.interfaces.IRedisQueue import IRedisQueue
from src.providers.interfaces.Ixiaomi_mimo_provider import IXiaomiMimoProvider


# cards generation
from src.cards_generation.scheduler import CardScheduler
from src.cards_generation.worker import CardWorker



load_dotenv()


class Container:
    """
    Composition Root del sistema.
    TODO lo que se construya aquí es accesible al resto de la app.
    """

    def __init__(self):
        # 🌱 ENV VARS
        self.database_url: str = os.getenv("DATABASE_URL")

        if not self.database_url:
            raise RuntimeError("DATABASE_URL no definida")

        # 🧱 Infraestructura
        self.engine: AsyncEngine = engine
        self.session_factory = AsyncSessionLocal
        self.db_session = get_db  # 👈 Para usar con Depends()

        # SeaweedFS S3 Client (ya validado en externals)
        self.s3_client = s3_client
        self.seaweed_s3_bucket = SEAWEED_S3_BUCKET

        # Provider SeaweedFS
        self.seaweed_fs: ISeaweedFS = SeaweedFS(
            s3_client=self.s3_client,
            default_bucket=self.seaweed_s3_bucket
        )

        # 🔴 REDIS CACHE CONFIG
        self.redis_client = redis_client

        # Queue provider
        self.redis_queue: IRedisQueue = RedisQueue(
            redis_client=self.redis_client
        )

        # �📦 Repositories
        self.data_source_repository: IDataSourceRepository = DataSourceRepository(
            session_factory=self.session_factory
        )
        self.card_repository: ICardRepository = CardRepository(
            session_factory=self.session_factory
        )

        # 🤖 LLM provider
        self.llm_provider: IXiaomiMimoProvider = XiaomiMimoProvider()
        # 🧠 Services
        self.data_source_service = DataSourceService(
            data_source_repository=self.data_source_repository,
            redis_queue=self.redis_queue,
        )

        # Cards generation worker
        self.card_worker = CardWorker(
            seaweed_fs=self.seaweed_fs,
            llm_provider=self.llm_provider,
            card_repository=self.card_repository,
        )

        # Cards generation scheduler
        self.card_scheduler = CardScheduler(
            redis_queue=self.redis_queue,
            worker=self.card_worker,
        )

# instancia única
container = Container()