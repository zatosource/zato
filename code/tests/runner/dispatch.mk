# Every goal of this run of make runs in one runner container, which the recipe of the first goal starts
# with the goals and the variables given on the command line.

Zato_Runner_Script := $(CURDIR)/code/tests/runner/run.sh

.PHONY: $(MAKECMDGOALS)

$(firstword $(MAKECMDGOALS)):
	@$(Zato_Runner_Script) $(MAKECMDGOALS) $(MAKEOVERRIDES)

$(wordlist 2,$(words $(MAKECMDGOALS)),$(MAKECMDGOALS)):
	@:
