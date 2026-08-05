.PHONY: up down build logs shell migrate revision test code demo

up:
	docker compose up -d --build

down:
	docker compose down -v

build:
	docker compose build

logs:
	docker compose logs -f app

shell:
	docker compose exec app sh

migrate:
	docker compose exec app alembic upgrade head

revision:
	docker compose exec app alembic revision --autogenerate -m "$(m)"

test:
	docker compose --profile test run --rm tests

demo:
	docker compose exec app python scripts/send_webhook.py --repeat 3

code:
	docker compose run --rm --no-deps -v "$(PWD):/app" app sh -c "\
		black app tests scripts && \
		isort app tests scripts && \
		mypy app && \
		flake8 --max-line-length=100 app tests scripts && \
		bandit -r app -q --configfile bandit.yaml"
