# GNU make reads this file before the Makefile. When Zato_Test_Runner_Root names the directory of the test runner,
# a run of make whose goals include a test goal runs in a test runner container of its own, and every other run of make,
# including each run inside a runner, reads the Makefile.

# The start of the run of make that the user invoked, which the nested runs of make and the runner container inherit,
# and from which code/tests/log_counter.py counts the time that it writes in front of each line of output
ifndef Zato_Test_Invocation_Start
export Zato_Test_Invocation_Start := $(shell date +%s.%N)
endif

ifdef Zato_Test_Runner_Root
include $(Zato_Test_Runner_Root)/goals.mk
endif

ifdef Zato_Runner_Dispatch
include $(Zato_Test_Runner_Root)/dispatch.mk
else
include $(CURDIR)/Makefile
ifdef Zato_Test_Runner_Root
include $(Zato_Test_Runner_Root)/clear.mk
endif
endif
