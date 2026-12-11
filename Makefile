# Run from the repo root.
.PHONY: db api mock web test reset-db sync

db:            ## start Postgres (port 5433)
	docker compose up -d db

api: db        ## real backend on :8000
	cd backend && uv run uvicorn app.main:app --reload --port 8000

mock: db       ## DEV ONLY: fake world on :8001 for frontend work (separate database)
	cd backend && MOCK_WORLD=1 DATABASE_URL=postgresql+psycopg://company:company@localhost:5433/company_mock \
		uv run uvicorn app.main:app --port 8001

web:           ## frontend dev server on :5173
	cd web && npm run dev

test:
	cd backend && uv run pytest -q

reset-db:      ## drop all tables in the real database (they are recreated at startup)
	docker compose exec -T db psql -U company -d company -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"

sync:          ## download the current portal data into data/
	scripts/sync-portal.sh
