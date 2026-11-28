# Convenience wrappers. Everything also works with plain `docker compose` commands (see README).
.PHONY: run stop test reset logs

run:
	docker compose up --build

stop:
	docker compose down

test:
	docker compose run --rm backend pytest -q

reset:
	docker compose down -v

logs:
	docker compose logs -f backend
