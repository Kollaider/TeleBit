# TeleBit: запуск и остановка одной парой команд.
# Windows: нужен GNU make (winget install ezwinports.make).

.PHONY: all start stop restart install backend frontend dist help

ifeq ($(OS),Windows_NT)
NPM := npm.cmd
else
NPM := npm
endif

all: start

help:
	@echo make start    - запустить API и UI в фоне
	@echo make stop     - остановить API и UI
	@echo make restart  - перезапустить
	@echo make install  - uv sync и npm install
	@echo make backend  - только FastAPI на 127.0.0.1:8765
	@echo make frontend - только Vite на 127.0.0.1:5173
	@echo make dist     - собрать поставку dist/TeleBit и архив dist/TeleBit.zip

install:
	uv sync
	cd frontend && $(NPM) install

start: install
	uv run python scripts/ctl.py start

stop:
	uv run python scripts/ctl.py stop

restart: stop start

backend:
	uv run uvicorn main:app --host 127.0.0.1 --port 8765 --reload

frontend:
	cd frontend && $(NPM) run dev -- --host 127.0.0.1 --port 5173

dist:
	uv run python scripts/build_dist.py
