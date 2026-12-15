.PHONY: install migrate prepare test run benchmark
install:
	python -m pip install -r requirements-dev.txt
migrate:
	python manage.py migrate
prepare: migrate
	python manage.py prepare_assessment
test:
	python scripts/check.py
run:
	python manage.py runserver
benchmark:
	python scripts/benchmark.py
