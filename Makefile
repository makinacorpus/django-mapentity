ifeq (, $(shell which docker-compose))
  docker_compose=docker compose
else
  docker_compose=docker-compose
endif

NODE_VERSION ?= $(shell tr -d '[:space:]' < .nvmrc)
export NODE_VERSION

-include Makefile.perso.mk

###########################
#          colors         #
###########################
PRINT_COLOR = printf
COLOR_SUCCESS = \033[1;32m
COLOR_DEBUG = \033[36m
COLOR_RESET = \033[0m

.PHONY: serve
serve:
	@$(PRINT_COLOR) "$(COLOR_SUCCESS) \n### Start server ###\n $(COLOR_RESET)\n"
	$(docker_compose) up

###########################
#          Lint           #
###########################
.PHONY: format
format:
	$(docker_compose) run --remove-orphans --no-deps --rm web ruff format mapentity test_project

.PHONY: lint
lint:
	$(docker_compose) run --remove-orphans --no-deps --rm web ruff check --fix mapentity test_project

.PHONY: force_lint
force_lint:
	$(docker_compose) run --remove-orphans --no-deps --rm web ruff check --fix --unsafe-fixes mapentity test_project

.PHONY: quality
quality: lint format

###########################
#          Test           #
###########################

verbose_level ?= 1
report ?= report -m
.PHONY: coverage
coverage:
	@$(PRINT_COLOR) "$(COLOR_SUCCESS) ### Start coverage ### $(COLOR_RESET)\n"
	$(docker_compose) run --rm --no-deps web bash -c "coverage run --parallel-mode --concurrency=multiprocessing ./manage.py test $(test_name) --parallel -v $(verbose_level) && coverage combine && coverage $(report) && coverage xml -o coverage.xml"
	rm -f .coverage*

.PHONY: test
test:
	@$(PRINT_COLOR) "$(COLOR_SUCCESS) ### Start tests ### $(COLOR_RESET)\n"
	$(docker_compose) run --rm --no-deps web ./manage.py test $(test_name) --parallel -v $(verbose_level)

.PHONY: messages_python messages_js messages
messages_python:
	$(docker_compose) run --rm --no-deps web ./manage.py makemessages -a --no-location --no-obsolete --no-wrap

messages_js:
	$(docker_compose) run --rm --no-deps web ./manage.py makemessages -a -d djangojs --no-location --no-obsolete --no-wrap --ignore=node_modules/** --ignore=mapentity/static/mapentity/dist/**

messages: messages_python messages_js

###########################
#        Frontend         #
###########################
.PHONY: frontend_install frontend_build frontend_watch
frontend_install:
	npm ci

frontend_build:
	npm run build

frontend_watch:
	npm run watch

.PHONY: install_layers serve_e2e run_e2e
install_layers:
	$(docker_compose) run --rm --no-deps web bash -c "./manage.py install_layer osm --order=0 && ./manage.py install_layer opentopomap --order=1 && ./manage.py install_layer ign cadastre --order=0 --overlay"

serve_e2e:
	$(docker_compose) run -e DJANGO_SETTINGS_MODULE=test_project.settings.e2e --rm --no-deps web bash -c "\
		./manage.py migrate && \
		./manage.py flush --no-input && \
		./manage.py update_permissions_mapentity && \
		./manage.py install_layer osm --order=0 && \
		./manage.py install_layer opentopomap --order=1 && \
		./manage.py install_layer ign cadastre --order=0 --overlay && \
		python -c \"import os, django; os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'test_project.settings.e2e'); django.setup(); from django.contrib.auth import get_user_model; get_user_model().objects.create_superuser('admin', 'admin@test.com', 'admin')\" && \
		./manage.py create_test_data --dummies 20 --cities 5 --roads 10 --geopoints 10"
	$(docker_compose) run -p 8000:8000 -e DJANGO_SETTINGS_MODULE=test_project.settings.e2e -v ./:/code/src --rm --no-deps web ./manage.py runserver --noreload 0.0.0.0:8000

BROWSER ?= electron
run_e2e:
	npx cypress run --browser $(BROWSER)
