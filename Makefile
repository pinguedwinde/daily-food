PORT ?= 8421
VENV := venv
PY   := $(VENV)/bin/python
# Charge un fichier d'environnement puis lance l'app
WITH_ENV = set -a; . ./$(1); set +a; $(2) $(PY) app.py

.DEFAULT_GOAL := help
.PHONY: help install run dev prod stop clean

help: ## Liste des commandes
	@grep -E '^[a-z]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-9s %s\n", $$1, $$2}'

$(VENV)/.installed: requirements.txt
	python3 -m venv $(VENV)
	$(VENV)/bin/pip install -q -r requirements.txt
	@touch $@

install: $(VENV)/.installed ## Crée le venv et installe les dépendances

run: install ## Lance l'app (http://localhost:$(PORT))
	$(call WITH_ENV,.env.dev)

dev: install ## Lance avec rechargement automatique
	$(call WITH_ENV,.env.dev,RELOAD=1)

prod: install ## Simule la production en local avec .env.prod (vrais contrôles de sécurité)
	$(call WITH_ENV,.env.prod)

stop: ## Arrête l'app qui écoute sur $(PORT)
	@lsof -ti :$(PORT) | xargs kill 2>/dev/null && echo "arrêté" || echo "rien à arrêter"

clean: ## Supprime le venv
	rm -rf $(VENV)
