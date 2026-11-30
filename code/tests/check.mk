.PHONY: zato-check

# The directory of this file, which every Makefile that includes it runs its tests through
Zato_Tests_Dir := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))

# The goals that only manage the state of test runs and run no tests, for which the checks below are not performed
# and whose lines neither resume a previous run nor record failures
Zato_Test_State_Goals := test-clear% test-runner-prune

# Each recipe line runs under bash with pipefail through recipe_shell.sh, which records a line that fails
# in /tmp/zato-test-failures.txt with its target. Make expands .SHELLFLAGS for each line, with the target in $@.
ifneq ($(filter-out $(Zato_Test_State_Goals),$(or $(MAKECMDGOALS),default)),)
SHELL := $(Zato_Tests_Dir)/recipe_shell.sh
.SHELLFLAGS = --target=$@ -o pipefail -c
endif

# The test targets that make was asked for, which tells recipe_shell.sh that the lines it runs belong to a test run
export Zato_Test_Goal := $(strip $(filter test%,$(MAKECMDGOALS)) $(Zato_Test_Goal))

# The identifier of this run of make and the state file of its goals, one per directory of a Makefile, which nested
# makes inherit. With them, recipe_shell.sh and the resume_first_failure pytest plugin resume every goal after a run
# that failed or was interrupted, skipping the stages that completed and starting each pytest run from the test
# that failed first or was interrupted. RESTART=1 starts the goal from scratch.
ifndef Zato_Resume_Run_Id
export Zato_Resume_Run_Id := $(shell date +%s%N)
export Zato_Resume_State_Path := \
	$(Zato_Tests_Dir)/.resume-state/$(notdir $(CURDIR))/$(subst $() ,+,$(or $(MAKECMDGOALS),default))
endif
export RESTART

Zato_Check_Script := $(Zato_Tests_Dir)/python/tutorial_endpoints_check.py

# The script that prints the build targets of the Rust artifacts that are older than their sources,
# and the directory of the Makefile that defines those targets
Zato_Rust_Build_Check_Script := $(Zato_Tests_Dir)/python/rust_build_check.py
Zato_Repository_Dir := $(abspath $(Zato_Tests_Dir)/../..)
Zato_Saved_Default_Goal := $(.DEFAULT_GOAL)

# The pytest plugin that appends each failure to /tmp/zato-test-failures.txt the moment it occurs.
# The root conftest loads it for the suites under code/tests/python, every other pytest run is prefixed
# with Zato_Test_Failure_Reports_Env and given Zato_Test_Failure_Reports.
Zato_Test_Lib_Dir := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))python/zato-common/lib)
Zato_Test_Failure_Reports_Env := PYTHONPATH=$(Zato_Test_Lib_Dir)
Zato_Test_Failure_Reports := -p failure_reports

zato-check:
	$(Zato_Test_Python) $(Zato_Check_Script)

.DEFAULT_GOAL := $(Zato_Saved_Default_Goal)

# The directories of the test runner containers on the host - the /tmp of each run and the upper directories
# of its overlays, one subdirectory per run
Zato_Runner_Logs_Root  := /tmp/zato-runs
Zato_Runner_State_Root := /var/tmp/zato-runs

ifneq ($(filter-out $(Zato_Test_State_Goals),$(filter test%,$(MAKECMDGOALS))),)
ifndef Zato_Check_Done
export Zato_Check_Done := 1
Zato_Check_Status := $(shell $(Zato_Test_Python) $(Zato_Check_Script) 1>&2 && echo ok)
ifneq ($(Zato_Check_Status),ok)
$(warning zato-check failed)
endif

# A test run against Rust artifacts older than their sources tests code that is no longer in the repository,
# so a nested make of the repository rebuilds them before the tests run. In a test runner, the build writes
# to the upper directory of the overlay of the runner, and on the host it stops while a runner is running.
# The nested make is not part of the test run, so it does not inherit the goal or the resume state of the run,
# and it builds from scratch, since the stages of an earlier build are not in the overlay of a new runner.
# The shell function of make passes none of the variables that a makefile exports, so the log counter
# is given the ones that it requires. Its output goes through the log counter to the console and to its own log file, and the log counter records
# its milestones apart from the progress of the run, whose milestones it would otherwise shift.
Zato_Rust_Rebuild_Log := /tmp/logs-rust-rebuild.txt
Zato_Rust_Rebuild_Progress_Dir := /tmp/zato-rust-rebuild-progress
Zato_Stale_Rust_Builds := $(strip $(shell $(Zato_Test_Python) $(Zato_Rust_Build_Check_Script)))
ifneq ($(Zato_Stale_Rust_Builds),)
Zato_Rust_Rebuild_Status := $(shell bash -o pipefail -c ' \
	rm -f $(Zato_Rust_Rebuild_Log) $(Zato_Rust_Rebuild_Log).counts; \
	{ echo ">>> Rebuilding the Rust artifacts that are older than their sources: $(Zato_Stale_Rust_Builds)"; \
	env -u Zato_Test_Goal -u Zato_Resume_Run_Id -u Zato_Resume_State_Path \
	$(MAKE) --no-print-directory -C $(Zato_Repository_Dir) RESTART=1 $(Zato_Stale_Rust_Builds); } 2>&1 | \
	Zato_Test_Progress_Dir=$(Zato_Rust_Rebuild_Progress_Dir) \
	Zato_Test_Invocation_Start=$(Zato_Test_Invocation_Start) Zato_Test_Invocation_Goals=$(Zato_Test_Invocation_Goals) \
	$(Zato_Test_Python) $(Zato_Tests_Dir)/log_counter.py $(Zato_Rust_Rebuild_Log)' 1>&2 && echo ok)
Zato_Stale_Rust_Builds := $(strip $(shell $(Zato_Test_Python) $(Zato_Rust_Build_Check_Script)))
ifneq ($(Zato_Rust_Rebuild_Status),ok)
$(error The Rust artifacts older than their sources could not be rebuilt with: make $(Zato_Stale_Rust_Builds))
endif
ifneq ($(Zato_Stale_Rust_Builds),)
$(error The Rust artifacts are still older than their sources after a rebuild: $(Zato_Stale_Rust_Builds))
endif
endif
endif
endif
