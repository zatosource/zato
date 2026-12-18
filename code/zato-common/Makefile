.PHONY: default ruff
MAKEFLAGS += --silent

PY = $(CURDIR)/../bin/python
export VIRTUAL_ENV = $(CURDIR)/..

Zato_Test_Python := $(PY)
include $(CURDIR)/../tests/check.mk

default: ruff

ruff:
	$(CURDIR)/../bin/ruff check $(CURDIR)/
