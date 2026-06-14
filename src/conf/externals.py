import os
import boto3
import redis
from dotenv import load_dotenv

load_dotenv()


# ============================================================
# 🌱 SEAWEEDFS / S3 CONFIG
# ============================================================
SEAWEED_S3_ENDPOINT = os.getenv("SEAWEED_S3_ENDPOINT")
SEAWEED_S3_ACCESS_KEY = os.getenv("SEAWEED_S3_ACCESS_KEY")
SEAWEED_S3_SECRET_KEY = os.getenv("SEAWEED_S3_SECRET_KEY")
SEAWEED_S3_BUCKET = os.getenv("SEAWEED_S3_BUCKET")

if not SEAWEED_S3_ENDPOINT:
    raise RuntimeError("SEAWEED_S3_ENDPOINT no definida")
if not SEAWEED_S3_ACCESS_KEY:
    raise RuntimeError("SEAWEED_S3_ACCESS_KEY no definida")
if not SEAWEED_S3_SECRET_KEY:
    raise RuntimeError("SEAWEED_S3_SECRET_KEY no definida")

# 🗂️ Cliente S3 para SeaweedFS
s3_client = boto3.client(
    's3',
    endpoint_url=SEAWEED_S3_ENDPOINT,
    aws_access_key_id=SEAWEED_S3_ACCESS_KEY,
    aws_secret_access_key=SEAWEED_S3_SECRET_KEY,
    region_name='us-east-1',  # SeaweedFS no usa regiones reales
)

# ============================================================
# 🔴 REDIS CACHE CONFIG
# ============================================================
REDIS_HOST = os.getenv("REDIS_HOST")
REDIS_PORT_STR = os.getenv("REDIS_PORT")
REDIS_PASSWORD = os.getenv("REDIS_PASSWORD")

if not REDIS_HOST:
    raise RuntimeError("REDIS_HOST no definida")
if not REDIS_PORT_STR:
    raise RuntimeError("REDIS_PORT no definida")
if not REDIS_PASSWORD:
    raise RuntimeError("REDIS_PASSWORD no definida")

try:
    REDIS_PORT = int(REDIS_PORT_STR)
except ValueError:
    raise RuntimeError(f"REDIS_PORT debe ser un número entero, recibido: {REDIS_PORT_STR}")

# 🔴 Cliente Redis
redis_client = redis.Redis(
    host=REDIS_HOST,
    port=REDIS_PORT,
    password=REDIS_PASSWORD,
    decode_responses=True,
    db=0
)

# Validar conexión a Redis
try:
    redis_client.ping()
    print(f"✅ Conexión a Redis establecida en {REDIS_HOST}:{REDIS_PORT}")
except Exception as e:
    raise RuntimeError(f"❌ No se pudo conectar a Redis en {REDIS_HOST}:{REDIS_PORT}: {str(e)}")


# ============================================================
# 🤖 OPENAI /  CONFIG
# ============================================================
API_KEY = os.getenv("API_KEY")
MODEL = os.getenv("MODEL")
OPENAI_API_BASE_URL = os.getenv("OPENAI_API_BASE_URL")

if not API_KEY:
    raise RuntimeError("API_KEY no definida")
if not MODEL:
    raise RuntimeError("MODEL no definida")
if not OPENAI_API_BASE_URL:
    raise RuntimeError("OPENAI_API_BASE_URL no definida")
