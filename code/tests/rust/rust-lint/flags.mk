# The lint levels of clippy, dylint and the scan of geiger.

ZATO_CLIPPY_FLAGS := \
	-W unused \
	-W future-incompatible \
	-W nonstandard-style \
	-W rust-2018-idioms \
	-W rust-2021-compatibility \
	-W let-underscore \
	-A let_underscore_drop \
	-W missing-docs \
	-D unsafe-code \
	-W clippy::pedantic \
	-W clippy::nursery \
	-W clippy::cargo \
	-D clippy::unwrap_used \
	-D clippy::expect_used \
	-D clippy::unwrap_in_result \
	-D clippy::panic \
	-D clippy::todo \
	-D clippy::unimplemented \
	-D clippy::unreachable \
	-D clippy::indexing_slicing \
	-A clippy::let_underscore_must_use \
	-D clippy::mem_forget \
	-D clippy::dbg_macro \
	-D clippy::min_ident_chars \
	-D clippy::allow_attributes_without_reason \
	-W clippy::as_conversions \
	-W clippy::clone_on_ref_ptr \
	-W clippy::map_err_ignore \
	-W clippy::print_stdout \
	-W clippy::print_stderr \
	-W clippy::single_char_lifetime_names \
	-W clippy::missing_docs_in_private_items \
	-W clippy::undocumented_unsafe_blocks \
	-A clippy::module_name_repetitions \
	-A clippy::missing_errors_doc \
	-A clippy::missing_panics_doc \
	-A clippy::similar_names \
	-A clippy::too_many_lines \
	-A clippy::must_use_candidate \
	-A clippy::multiple_crate_versions \
	-D warnings

DYLINT_GIT  := https://github.com/trailofbits/dylint
DYLINT_TAG  := v5.0.0
DYLINT_LIBS := --git $(DYLINT_GIT) --tag $(DYLINT_TAG) --pattern examples/general

ZATO_DYLINT_FLAGS_COMMON := \
	-D non-local-effect-before-error-return \
	-D crate-wide-allow \
	-D await-holding-span-guard \
	-D basic-dead-store \
	-D incorrect-matches-operation \
	-D wrong-serialize-struct-arg \
	-D abs-home-path

ZATO_DYLINT_FLAGS := -A non-thread-safe-call-in-test $(ZATO_DYLINT_FLAGS_COMMON)

# geiger turns any warning into a failing exit, and its scan-coverage warnings are noise -
# "never scanned" fires for files embedded through include_str! (pyo3's guide .md, icu's
# .rs.data blobs) and, nondeterministically, for source files it did scan on the previous
# run, so neither it nor "No metrics found" can gate the pipeline. Both are tolerated below,
# the unsafe usage table stays the deliverable, and a run that fails for any other reason -
# a compile error, a crash - still fails the target. No grep -q anywhere - with pipefail
# a -q grep that quits early kills the pipe upstream and flips the pipeline's status.
# The tolerated noise is also left out of what gets printed, together with geiger's
# "Failed to match (ignoring source)" lines, the files its own parser cannot read and
# the raw cargo artifact messages it echoes.
GEIGER_NOISE := ^Failed to match \(ignoring source\) package:|^Failed to parse file:|^WARNING: Dependency file was never scanned:|^WARNING: .*No metrics found|^error: Found [0-9]+ warnings$$|^\{"\$$message_type":"artifact",

# Runs cargo deny with the configuration $(2) on each manifest of $(1), and fails once all of them were audited
# if any of them failed.
define Zato_Rust_Deny
	. $(HOME)/.cargo/env && \
	failed=""; \
	for manifest in $(1); do \
		echo ">>> cargo deny $$manifest"; \
		cargo deny --manifest-path $$manifest --config $(2) check || failed="$$failed $$manifest"; \
	done; \
	if [ -n "$$failed" ]; then printf 'cargo deny failed for:%s\n' "$$failed"; exit 1; fi
endef

# Runs geiger on each manifest of $(1), failing on anything other than the noise of GEIGER_NOISE.
define Zato_Geiger
	. $(HOME)/.cargo/env && \
	for manifest in $(1); do \
		out=$$(cargo geiger --manifest-path $$manifest 2>&1); \
		status=$$?; \
		echo "$$out" | grep -Ev '$(GEIGER_NOISE)'; \
		if [ $$status -ne 0 ]; then \
			errline=$$(echo "$$out" | grep -E '^error: Found [0-9]+ warnings$$'); \
			if [ -z "$$errline" ]; then exit $$status; fi; \
			bad=$$(echo "$$out" | grep '^WARNING:' | grep -Ev 'was never scanned:|No metrics found'); \
			if [ -n "$$bad" ]; then printf 'Real geiger findings:\n%s\n' "$$bad"; exit $$status; fi; \
		fi; \
	done
endef
