# GNU make reads this file before the Makefile. A run of make whose goals include a test goal runs in a test runner
# container of its own, and every other run of make, including each run inside a runner, reads the Makefile.

include $(CURDIR)/code/tests/runner/goals.mk

ifdef Zato_Runner_Dispatch
include $(CURDIR)/code/tests/runner/dispatch.mk
else
include $(CURDIR)/Makefile
include $(CURDIR)/code/tests/runner/clear.mk
endif
