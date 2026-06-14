# 🃏 Aurora Cards — Worker de generación de flashcards

Microservicio worker que toma PDFs desde **SeaweedFS** (S3-compatible), extrae contenido multimodal (texto + imágenes), se lo manda a un **LLM vía OpenRouter** y persiste las flashcards generadas en PostgreSQL.

El modelo se configura por env var. Actualmente en prod apunta a `xiaomi/mimo-v2.5` (con `reasoning` habilitado), pero es trivial cambiar a cualquier modelo que soporte `response_format: json_object` y multimodal.

---

## Pipeline (de principio a fin)

```
POST /api/v1/card/creation { user_id, data_source_id }
        │
        ▼
DataSourceService — valida existencia, lee file_metadata, encola en Redis ZSET
        │
        ▼
CardScheduler (loop async) — pop ZSET, semáforo SETNX, rerank perdedores
        │
        ▼
CardWorker.handle() por cada tarea:
  1. Descarga PDF de SeaweedFS
  2. Clasifica páginas (detección de blanks vía entropía)
  3. Filtra blanks
  4. Divide páginas útiles en batches de 10
  5. Por cada batch → extrae contenido multimodal (texto / imágenes / mixto)
  6. Por cada batch SECUENCIALMENTE:
       a. Llama al LLM con 2 intentos máximos (1 retry si falla JSON)
       b. Valida respuesta con Pydantic (LLMResponseDTO + LLMCardDTO)
       c. Bulk insert en UNA transacción (chunked a 500 filas)
  7. Notifica al orquestador (localhost:15002) que las cards están listas
```

---

## Cosas importantes (léelas)

### 🐘 Cards que se guardan

La entidad `Card` tiene estas columnas propias:

| Columna | Tipo | Descripción |
|---|---|---|
| `id` | int | PK auto |
| `topic_id` | int | FK → topics |
| `data_source_id` | int | FK → data_sources |
| `question` | varchar(2000) | La pregunta |
| `difficulty` | varchar(10) | `Easy` / `Medium` / `Hard` |
| `type` | varchar(10) | `Multiple` / `Boolean` |
| `data` | jsonb | El resto: answer, options, pista, feedback |
| `created_at` | timestamptz | Default now() |

El LLM devuelve los campos en **camelCase** y **lowercase** para type/difficult. El handler mapea automáticamente:

- `type: "boolean"` → `CardType.BOOLEAN` (`"Boolean"`)
- `type: "multiple"` → `CardType.MULTIPLE` (`"Multiple"`)
- `difficult: "Easy"/"Medium"/"Hard"` → se pasa igual

### 🔁 Reintentos del LLM

- **2 intentos** por batch (el primero + 1 retry si falla).
- Si falla el JSON parse (no es un `{}` válido) → reintento con el mismo payload.
- Si el provider lanza `ValueError` (contenido vacío) o cualquier excepción → reintento.
- Si ambos intentos fallan → el batch se marca como `failed`, se loggea, y se sigue con el siguiente batch.
- Sleep de 2 segundos entre reintentos (para no martillear la API).
- Timeout global de **20 minutos** por batch (configurable vía `BATCH_TIMEOUT_SECONDS`).

### ✅ Validación de cards individuales

- El JSON raíz se valida con `LLMResponseDTO` (Pydantic).
- Cada card se valida con `LLMCardDTO`.
- Si **una card individual** falla validación (e.g., answer no coincide con type, options inválidas) → se descarta **solo esa card**, el resto se persiste.
- Si el JSON raíz es válido pero **0 cards pasan validación** → el batch se considera fallido.

### ⏱️ Concurrencia

- **UN batch a la vez** a nivel global. El semáforo en Redis (`SETNX` con TTL de 1h) lo garantiza.
- Los batches dentro de un mismo PDF se procesan **secuencialmente** (no en paralelo).
- Si llegan múltiples trabajos a la cola, el scheduler saca el Top 20, el de mayor prioridad gana, y los perdedores reciben un descuento de `+2` en prioridad (rerank).

### 📬 Notificación al orquestador

Cuando todas las cards de un data source se han generado, el worker notifica al orquestador en `http://localhost:15002/api/v1/messages/cards`. Si no está disponible, solo loggea un warning — no es crítico.

---

## Endpoints

| Método | Ruta | Descripción |
|---|---|---|
| `GET` | `/` | Healthcheck |
| `GET` | `/health` | Healthcheck con ping a DB |
| `POST` | `/api/v1/card/creation` | Iniciar generación desde un data source |

**Payload de creación:**
```json
{
  "user_id": 1,
  "data_source_id": 42
}
```

---

## Variables de entorno

```env
# ── PostgreSQL ──
DATABASE_URL=postgresql+asyncpg://dev:password@localhost:3050/poss_db

# ── SeaweedFS (S3) ──
SEAWEED_S3_ENDPOINT=http://localhost:8275
SEAWEED_S3_ACCESS_KEY=local-dev
SEAWEED_S3_SECRET_KEY=local-dev
SEAWEED_S3_BUCKET=datasources

# ── Redis ──
REDIS_HOST=localhost
REDIS_PORT=6372
REDIS_PASSWORD=maverick_pass

# ── OpenRouter (LLM) ──
API_KEY=sk-or-v1-...
MODEL=xiaomi/mimo-v2.5
OPENAI_API_BASE_URL=https://openrouter.ai/api/v1
```

---

## Ejecutar

```bash
# 1. Entorno virtual
python -m venv env && source env/bin/activate

# 2. Dependencias
pip install -r req.txt

# 3. Arrancar
uvicorn src.main:app --reload --host 0.0.0.0 --port 8000
```

El `CardScheduler` arranca automáticamente como parte del lifespan de FastAPI — no hay que hacer nada extra.

---

## Estructura del proyecto

```
src/
├── cards_generation/              # 🎯 El core
│   ├── handler/
│   │   ├── card_prompt.py         # System prompt (instrucciones + schema + few-shot)
│   │   └── llm_handler.py         # LLM call, retry, validación, persistencia
│   ├── scheduler.py               # Loop async: semáforo, cola ZSET, rerank
│   └── worker.py                  # Pipeline completo (PDF → LLM → DB)
├── conf/
│   ├── container.py               # Composition Root (DI)
│   ├── db.py                      # Engine + AsyncSession
│   ├── externals.py               # Init Redis, S3, OpenRouter
│   └── routes.py                  # Registro routers
├── controllers/
│   └── card.py                    # POST /api/v1/card/creation
├── dto/
│   ├── card_dtos.py               # CardResponseDTO
│   ├── data_source_dtos.py        # GenerateCardsDTO, DataSourceResponseDTO
│   └── llm_card_dto.py            # LLMCardDTO, LLMResponseDTO (Pydantic)
├── entities/
│   ├── card.py                    # SQLAlchemy: cards
│   ├── data_source.py
│   ├── enums/
│   │   ├── cards.py               # CardDifficulty, CardType
│   │   └── data_sources.py        # DataSourceStatus
│   ├── subject.py
│   ├── topic.py
│   └── user.py
├── mappers/
│   ├── response_mappers.py
│   └── succes_response.py
├── middlewares/
│   └── validation_middleware.py
├── providers/
│   ├── classes/
│   │   ├── xiaomi_mimo_provider.py    # Provider activo (Xiaomi MiMo con parseo robusto)
│   │   ├── deepseek_provider.py       # Provider legacy (ya no se usa)
│   │   ├── RedisQueue.py              # Cola Redis ZSET
│   │   └── seaweedFS.py               # Cliente S3
│   └── interfaces/
│       ├── Ixiaomi_mimo_provider.py
│       ├── Ideepseek_provider.py
│       ├── IRedisQueue.py
│       └── IseaweedFS.py
├── repositories/
│   ├── classes/
│   │   ├── card_repository.py         # CRUD + bulk_create con chunking
│   │   └── data_source_repository.py
│   └── interfaces/
├── services/
│   └── classes/
│       └── data_source_service.py     # Validación + encolado
├── utils/
│   ├── file_validator.py
│   ├── page_utils.py                  # page_analyzer, text_extractor, page_to_image
│   ├── pdf_analyzer.py                # Análisis composición PDF
│   └── pdf_batch_utils.py             # Clasificación, filtrado, batches, extraction
└── main.py                            # FastAPI app + lifespan
```

---

## Formato de respuesta del LLM

El modelo debe responder con JSON exactamente así (validado por `LLMResponseDTO`):

```json
{
  "cards": [
    {
      "question": "Pregunta clara y autónoma (max 2000 chars)",
      "type": "boolean",
      "difficult": "Medium",
      "answer": true,
      "pista": "Pista sin revelar la respuesta (max 1000 chars)",
      "feedback": "Explicación detallada de la respuesta",
      "options": null
    },
    {
      "question": "¿Qué es X?",
      "type": "multiple",
      "difficult": "Hard",
      "answer": 2,
      "pista": "Pista orientadora",
      "feedback": "Por qué la 2 es correcta y las otras no",
      "options": ["Opción A", "Opción B", "Opción C", "Opción D"]
    }
  ]
}
```

Reglas:
- **`type: "boolean"`** → answer es `true`/`false`, options debe ser `null`.
- **`type: "multiple"`** → answer es el índice **0-based** de la correcta en options, options debe tener 3-4 strings.
- **`pista`** NUNCA debe revelar la respuesta directa o indirectamente.
- Se esperan **2-20 cards** por batch. No es obligatorio llegar a 20 — calidad > cantidad.

---

## Notas para desarrolladores

- El provider activo es `XiaomiMimoProvider` (en `providers/classes/`). Tiene parseo JSON robusto con regex fallback por si el modelo devuelve markdown fences o caracteres raros.
- Hay un `DeepSeekProvider` legacy que ya no se usa. Si se quiere cambiar, solo hay que tocar el `container.py`.
- El system prompt (`card_prompt.py`) dice "DeepSeek V4 Flash" pero es irrelevante — es solo texto que se le manda al modelo. Si cambias de modelo, actualízalo.
- Los PDFs se descargan a un archivo temporal (`tempfile.NamedTemporaryFile`) que se elimina en el `finally`.
- El `bulk_create` de `CardRepository` hace chunking de 500 filas para respetar el límite de parámetros de PostgreSQL (~32767).
