.PHONY: default ruff
MAKEFLAGS += --silent

PY = $(CURDIR)/../bin/python
export VIRTUAL_ENV = $(CURDIR)/..

default: ruff

ruff:
	$(CURDIR)/../bin/ruff check $(CURDIR)/
