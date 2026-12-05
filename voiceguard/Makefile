PY ?= python

.PHONY: start install demo test evaluate bench lock docker
start:
	$(PY) scripts/start.py
install:
	$(PY) -m pip install -r requirements-dev.txt
	$(PY) -m pip install --no-deps -e .
demo:
	$(PY) -m voiceguard demo
test:
	$(PY) -m pytest --cov
evaluate:
	$(PY) -m voiceguard evaluate
bench:
	$(PY) -m voiceguard bench --sizes 1000 10000 100000 --workers 1 2 4
docker:
	docker compose up --build
lock:
	uv pip compile requirements.in --universal --python-version 3.12 -o requirements.txt
	uv pip compile requirements-core.in -c requirements.txt --universal --python-version 3.12 -o requirements-core.txt
	uv pip compile requirements-dev.in -c requirements.txt --universal --python-version 3.12 -o requirements-dev.txt
