# Data Analyzer

Natural language → PostgreSQL → interactive charts.

## Quick Start

### Backend

```bash
cd backend
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# Edit .env — set DATABASE_URL and ANTHROPIC_API_KEY

uvicorn main:app --reload --port 8000
```

### Frontend

```bash
cd frontend
npm install
npm run dev
# Opens at http://localhost:5173
```

## Usage

1. Start the backend (connects to your PostgreSQL)
2. Start the frontend
3. Open http://localhost:5173
4. Ask questions like:
   - "Show me total revenue by month"
   - "What are the top 10 customers by order count?"
   - "Break this down by product category"

## Read-Only Guarantee

Users can **never** modify your database. Three enforcement layers:

1. **LLM prompt** — instructs Claude to generate only SELECT
2. **SQL validator** — blocks INSERT/UPDATE/DELETE/DROP and more
3. **Transaction** — every query runs in `BEGIN TRANSACTION READ ONLY`

## Architecture

```
User → React UI → FastAPI → Claude (NL→SQL) → asyncpg (read-only) → PostgreSQL
                          ↓
                     Chart classifier → Recharts
```

## Environment Variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `DATABASE_URL` | Yes | — | PostgreSQL connection string |
| `ANTHROPIC_API_KEY` | Yes | — | Claude API key |
| `MAX_ROWS` | No | 1000 | Max rows returned per query |
| `LOG_LEVEL` | No | INFO | Python log level |
| `PORT` | No | 8000 | Backend port |
