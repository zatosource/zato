# GNU make reads this file before the Makefile. When Zato_Test_Runner_Root names the directory of the test runner,
# a run of make whose goals include a test goal runs in a test runner container of its own, and every other run of make,
# including each run inside a runner, reads the Makefile.

# The start of the run of make that the user invoked and its goals joined with a plus sign, which the nested runs of make
# and the runner container inherit, and which code/tests/log_counter.py writes in front of each line of output
Zato_Empty :=
Zato_Space := $(Zato_Empty) $(Zato_Empty)

ifndef Zato_Test_Invocation_Start
export Zato_Test_Invocation_Start := $(shell date +%s.%N)
export Zato_Test_Invocation_Goals = $(subst $(Zato_Space),+,$(or $(strip $(MAKECMDGOALS)),$(.DEFAULT_GOAL)))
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
