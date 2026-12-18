
.PHONY: build test test-response-cache ruff

MAKEFLAGS += --silent

Zato_Python_Dir=$(CURDIR)/../bin
Zato_Package_Name=zato-server

Zato_Test_Python := $(Zato_Python_Dir)/py
include $(CURDIR)/../tests/check.mk

test:
	echo "Running tests in $(Zato_Package_Name)"
	$(Zato_Test_Failure_Reports_Env) $(Zato_Python_Dir)/pytest $(CURDIR)/test/zato/test_io_*.py -s \
		$(Zato_Test_Failure_Reports)
	$(Zato_Test_Failure_Reports_Env) $(Zato_Python_Dir)/pytest $(CURDIR)/test/zato/commands_/ -s \
		$(Zato_Test_Failure_Reports)

test-response-cache:
	echo "Running response cache tests in $(Zato_Package_Name)"
	$(Zato_Test_Failure_Reports_Env) $(Zato_Python_Dir)/pytest \
		$(CURDIR)/test/zato/connection/http_soap/test_response_cache*.py -v $(Zato_Test_Failure_Reports)

ruff:
	echo "Running ruff in $(Zato_Package_Name)"
	$(Zato_Python_Dir)/ruff check $(CURDIR)/
