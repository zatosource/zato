# The test goals that run on the host, because their suites drive the zato-4.1 container of the environment
# of the user, which the Docker daemon of a runner does not reach
Zato_Runner_Host_Goals := test-mcp test-llm

# The test goals that only manage the state of the runners and run no tests
Zato_Runner_State_Goals := test-clear% test-runner-prune

# The goals of this run of make that a runner container runs
Zato_Runner_Goals := $(filter-out $(Zato_Runner_State_Goals) $(Zato_Runner_Host_Goals),$(filter test-%,$(MAKECMDGOALS)))

# A run of make inside a runner never starts another runner
ifndef Zato_Runner_Inside
ifneq ($(Zato_Runner_Goals),)
Zato_Runner_Dispatch := 1
endif
endif
