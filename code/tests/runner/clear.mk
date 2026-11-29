# A test-clear-<name> target for each test-<name> target of the Makefiles read so far, which removes the logs
# and the resume state of the runs of that target.

Zato_Runner_Container_Prefix := zato-runner-
Zato_Runner_Volume_Prefix    := zato-runner-docker-
Zato_Runner_Image_Name       := zato-test-runner

Zato_Runner_Test_Targets := $(sort $(filter-out test-clear% test-runner-prune,\
	$(shell grep -ohP '^test-[a-z0-9-]+(?=:)' $(MAKEFILE_LIST))))

Zato_Runner_Clear_Targets := $(patsubst test-%,test-clear-%,$(Zato_Runner_Test_Targets))

define Zato_Runner_Clear_Target
test-clear-$(patsubst test-%,%,$(1)):
	@if docker container inspect $(Zato_Runner_Container_Prefix)$(1) > /dev/null 2>&1; then \
		echo ">>> $(1) is running in $(Zato_Runner_Container_Prefix)$(1)"; \
		exit 1; \
	fi
	rm -rf $(Zato_Runner_Logs_Root)/$(1) $(Zato_Runner_State_Root)/$(1)
endef

$(foreach target,$(Zato_Runner_Test_Targets),$(eval $(call Zato_Runner_Clear_Target,$(target))))

.PHONY: $(Zato_Runner_Clear_Targets) test-runner-prune

test-runner-prune: ## Remove the image cache volumes of the test runners and the runner images.
	docker volume ls --quiet --filter name=^$(Zato_Runner_Volume_Prefix) | xargs --no-run-if-empty docker volume rm
	docker image ls --quiet $(Zato_Runner_Image_Name) | xargs --no-run-if-empty docker image rm --force
