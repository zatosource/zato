.PHONY: build install clean default \
	server-build ipc-build kafka-build scheduler-build ha-node-build io-build common-core-build pg-wire-build queue-bridge-build \
	rust-root-build \
	server-install ipc-install kafka-install scheduler-install ha-node-install io-install common-core-install pg-wire-install \
	queue-bridge-install \
	health-install health-build health-clean \
	ruff ty ty-all \
	qa-reqs-install ty-install unify \
	analytics update cron-update update-on-prem-gateway stop-server restart-server restart-server-with-scheduler \
	stop-dashboard restart-dashboard scheduler queue-bridge on-prem-gateway on-prem-gateway-hub file-listener sftp api-portal api-portal-demo api-portal-tutorial b2b-portal mcp-demo \
	help install-fhir-converter \
	health-ruff health-clippy \
	hl7-haproxy \
	quickstart dashboard server listener haproxy dev sbom scalar-update themes css

MAKEFLAGS += --silent --no-print-directory

CARGO_ENV := $(HOME)/.cargo/env
LOAD_CARGO_ENV := if [ -f $(CARGO_ENV) ]; then . $(CARGO_ENV); fi

# IBM MQ redistributable client, needed by the queue bridge at runtime
MQ_CLIENT_DIR := $(CURDIR)/lib/mqm
MQ_CLIENT_LIB := $(MQ_CLIENT_DIR)/lib64/libmqm_r.so

# Scalar bundle for the API portal - the version is pinned in package.json
SCALAR_PACKAGE_JSON := $(CURDIR)/code/zato-openapi/package.json
SCALAR_BUNDLE := $(CURDIR)/code/zato-openapi/src/zato/openapi/app/static/scalar/scalar.standalone.js

SITE_PACKAGES := $(shell $(CURDIR)/code/bin/python -c "import sysconfig; print(sysconfig.get_paths()['purelib'])" 2>/dev/null)

ZATO_PY := $(CURDIR)/code/bin/python

# Every recipe and its subprocesses resolve the zato command of this repository from PATH
export PATH := $(CURDIR)/code/bin:$(PATH)

# The venv linters qa-reqs-install provides, pinned in code/qa-requirements.txt
RUFF := $(CURDIR)/code/bin/ruff
TY := $(CURDIR)/code/bin/ty

# ----------------------------------------------------------------------------
# Zato_Health_Root - needed by health and lint targets only.
# Existing build/install/clean/restart targets work without it.
# ----------------------------------------------------------------------------

Zato_Health := $(Zato_Health_Root)
Zato_Libs   := $(CURDIR)/code/zato-libs

# ----------------------------------------------------------------------------
# Zato_Ext_Root
# ----------------------------------------------------------------------------

Zato_Rust_Prebuilt := $(CURDIR)/code/support-linux/zato-rust

# Installs the prebuilt Python extension module $(1) into the site-packages directory, in place of any earlier copy of it
define Zato_Rust_Install_Extension
	rm -rf $(SITE_PACKAGES)/$(1) $(SITE_PACKAGES)/$(1)-*.dist-info
	cp -r $(Zato_Rust_Prebuilt)/$(1) $(SITE_PACKAGES)/$(1)
endef

# Installs the prebuilt executable $(1) into code/bin
define Zato_Rust_Install_Executable
	rm -f $(CURDIR)/code/bin/$(1)
	cp $(Zato_Rust_Prebuilt)/bin/$(1) $(CURDIR)/code/bin/$(1)
endef

# ----------------------------------------------------------------------------
# Zato_Ty_Root - the ty source tree whose binary replaces the ty of qa-requirements.txt.
# Needed by qa-reqs-install and ty-install only.
# ----------------------------------------------------------------------------

Zato_Ty := $(Zato_Ty_Root)

# ############################################################################
# Build targets
# ############################################################################

default: dev

build: common-core-build pg-wire-build server-build ipc-build kafka-build scheduler-build ha-node-build io-build queue-bridge-build
# build: ... fhir-rust-build  # FHIR commented out for now

server-build:
	@echo ">>> Installing server"
	$(call Zato_Rust_Install_Extension,zato_server_core)

ipc-build:
	@echo ">>> Installing the shared memory region of the server"
	$(call Zato_Rust_Install_Extension,zato_ipc_core)

kafka-build:
	@echo ">>> Installing the Kafka engine of the server worker"
	$(call Zato_Rust_Install_Extension,zato_kafka_core)

scheduler-build:
	@echo ">>> Installing scheduler"
	$(call Zato_Rust_Install_Executable,_zato_scheduler)

ha-node-build:
	@echo ">>> Installing the active-standby node"
	$(call Zato_Rust_Install_Executable,_zato_ha_node)

io-build:
	@echo ">>> Installing I/O"
	$(call Zato_Rust_Install_Extension,zato_input_output)

common-core-build:
	@echo ">>> Installing common-core"
	$(call Zato_Rust_Install_Extension,zato_common_core)

pg-wire-build:
	@echo ">>> Installing pg-wire"
	$(call Zato_Rust_Install_Extension,zato_pg_wire)

rust-root-build: ## Build Zato_Ext_Root.
	@if [ -z "$(Zato_Ext_Root)" ]; then echo "ERROR: Zato_Ext_Root is not set"; exit 1; fi
	$(MAKE) -C $(Zato_Ext_Root) build

queue-bridge-build:
	@echo ">>> Installing queue-bridge"
	$(call Zato_Rust_Install_Executable,_zato_queue_bridge)

fhir-rust-build:
	@echo ">>> Building FHIR Rust extension"
	@if [ -z "$(Zato_Health)" ]; then echo "ERROR: Zato_Health_Root is not set"; exit 1; fi
	$(MAKE) -C $(Zato_Health) fhir-rust-build

fhir-rust-clean:
	@if [ -z "$(Zato_Health)" ]; then echo "ERROR: Zato_Health_Root is not set"; exit 1; fi
	rm -rf $(Zato_Health)/rust/target

health-build: ## Build the healthcare Rust extensions and copy .so files into zato-libs.
	@if [ -z "$(Zato_Health)" ]; then echo "ERROR: Zato_Health_Root is not set"; exit 1; fi
	$(MAKE) -C $(Zato_Health) build

# ############################################################################
# Run targets
# ############################################################################

queue-bridge:
	@if [ -f $(MQ_CLIENT_LIB) ]; then \
		Zato_MQ_Client_Lib=$(MQ_CLIENT_LIB) $(CURDIR)/code/bin/_zato_queue_bridge; \
	else \
		$(CURDIR)/code/bin/_zato_queue_bridge; \
	fi

on-prem-gateway: ## The on-prem gateway built and run from the source tree in Zato_On_Prem_Gateway_Root, enrolled with the hub on this machine.
	token=$$($(ZATO_PY) -m zato.server.on_prem_gateway_local --server-dir $(Zato_Server_Dir)) && \
		$(MAKE) -C $(Zato_On_Prem_Gateway_Root) run Token=$$token

# Without a load balancer, the address in an enrollment token has the port of the hub
on-prem-gateway-hub: ## The on-prem gateway hub built and run from the source tree in Zato_On_Prem_Gateway_Root.
	$(MAKE) -C $(Zato_On_Prem_Gateway_Root) hub

file-listener:
	$(CURDIR)/code/bin/py $(CURDIR)/code/zato-common/src/zato/common/file_transfer/listener.py

sftp: ## Three development OpenSSH SFTP servers in containers on ports 33101-33103 for local file transfer work, each logging under its own label.
	$(CURDIR)/code/bin/py $(CURDIR)/code/zato-common/src/zato/common/sftp_dev/run.py

api-portal:
	$(ZATO_PY) -m zato.openapi.app.run

api-portal-demo: export Zato_API_Portal_Header_Title = Demo portal
api-portal-demo: ## Healthcare demo for the API portal - services, security definitions, groups and REST channels, then the portal itself.
	$(ZATO_PY) -m zato.openapi.portal.demo.install --server-dir $(Zato_Server_Dir) --zato $(CURDIR)/code/bin/zato
	echo "API portal: http://localhost:$(Zato_Port_API_Portal)"
	$(MAKE) api-portal

b2b-portal: ## A static mockup of the B2B portal, with sample data and no server behind it.
	echo "B2B portal: http://localhost:8186/"
	$(ZATO_PY) -m zato.common.b2b.portal.run

api-portal-tutorial: export Zato_API_Portal_Header_Title = Main tutorial
api-portal-tutorial: ## The main tutorial for the API portal - its service, connections, API key, REST channel and scheduler job, then the portal itself.
	$(ZATO_PY) -m zato.openapi.portal.demo.tutorial --server-dir $(Zato_Server_Dir)
	echo "API portal: http://localhost:$(Zato_Port_API_Portal)"
	$(MAKE) api-portal

# The container the MCP healthcare demo runs in and the host ports its Dashboard and its server are published on
Zato_MCP_Demo_Image          ?= ghcr.io/zatosource/zato-4.1:latest
Zato_MCP_Demo_Port_Dashboard ?= 8283
Zato_MCP_Demo_Port_Server    ?= 11323

mcp-demo: ## A Zato container with the MCP healthcare demo - the main tutorial, HL7 MLLP and FHIR, the healthcare analytics services with their databases and the MCP gateway exposing them.
	echo "Dashboard:   http://localhost:$(Zato_MCP_Demo_Port_Dashboard)/zato/demo-config/"
	echo "MCP gateway: http://localhost:$(Zato_MCP_Demo_Port_Server)/mcp/healthcare (Authorization: Bearer healthcare-demo)"
	docker run --rm --name zato-mcp-demo \
		-p $(Zato_MCP_Demo_Port_Dashboard):8183 \
		-p $(Zato_MCP_Demo_Port_Server):11223 \
		-e Zato_Demo_Config_Sets=tutorial,mcp \
		$(Zato_MCP_Demo_Image)

# ############################################################################
# Quickstart dev targets
# ############################################################################

# Zato_Database_Setup_Script names a script that prepares the role and the database that the Zato_Database_* variables select
quickstart:
	if [ -n "$$Zato_Database_Setup_Script" ]; then "$$Zato_Database_Setup_Script"; fi
	Zato_Metrics_Password=$(Zato_Metrics_Password) zato quickstart ~/env/qs-1 --force --password=$(Zato_Password) --verbose

dashboard:
	clear
	cd ~/env/qs-1/ && zato start web-admin/ --fg --verbose

server:
	clear
	cd ~/env/qs-1/ && Zato_SSL_Dir=$(HAPROXY_DEV_DIR) Zato_Lets_Encrypt_HAProxy_Config=$(HAPROXY_DEV_DIR)/haproxy.cfg \
		zato start server1/ --fg --verbose

scheduler:
	clear
	cd ~/env/qs-1/ && zato start scheduler/ --fg --verbose

Zato_Server_Dir ?= $(HOME)/env/qs-1/server1

# Which file-watching method the listener uses - Kubernetes needs polling
# because ConfigMap updates arrive as symlink swaps that inotify does not report
Zato_File_Listener_Observer ?= inotify

listener:
	$(ZATO_PY) $(CURDIR)/code/zato-common/src/zato/common/file_transfer/listener.py $(Zato_Server_Dir)/pickup/incoming/services/ --observer $(Zato_File_Listener_Observer)

# The name the Docker image's entrypoint invokes
file-pickup-listener: listener

# Where the certificates, keys and CA certificates that outgoing connections read are kept
Zato_TLS_Material_Dir ?= /opt/hot-deploy/ssl

# Reports changed TLS material to the server, which refreshes the outgoing connections that read it
tls-material-listener:
	$(ZATO_PY) $(CURDIR)/code/zato-common/src/zato/common/file_transfer/listener.py $(Zato_TLS_Material_Dir) --tls-material --observer $(Zato_File_Listener_Observer)

haproxy:
	@mkdir -p $(HAPROXY_DEV_DIR)
	@touch $(HOME)/env/qs-1/blocked-paths.txt
	@if [ -f $(HAPROXY_DEV_DIR)/zato.pem ]; then \
		cp $(HAPROXY_DEV_DIR)/zato.pem $(HAPROXY_DEV_DIR)/user.pem; \
	else \
		rm -f $(HAPROXY_DEV_DIR)/user.pem; \
	fi
	@if [ "$(Zato_SSL_Key_Algorithm)" = "rsa" ]; then \
		openssl genrsa -out $(HAPROXY_DEV_DIR)/auto.key $(Zato_SSL_Key_Size); \
	else \
		openssl ecparam -genkey -name secp384r1 -out $(HAPROXY_DEV_DIR)/auto.key; \
	fi
	@openssl req -new -key $(HAPROXY_DEV_DIR)/auto.key -out $(HAPROXY_DEV_DIR)/auto.csr \
		-subj "$(Zato_SSL_Subject)" \
		-addext "$(Zato_SSL_Subject_Alt_Name)"
	@openssl x509 -req -days $(Zato_SSL_Cert_Days) -in $(HAPROXY_DEV_DIR)/auto.csr \
		-signkey $(HAPROXY_DEV_DIR)/auto.key -out $(HAPROXY_DEV_DIR)/auto.crt -copy_extensions copy
	@cat $(HAPROXY_DEV_DIR)/auto.crt $(HAPROXY_DEV_DIR)/auto.key > $(HAPROXY_DEV_DIR)/auto.pem
	@rm -f $(HAPROXY_DEV_DIR)/auto.key $(HAPROXY_DEV_DIR)/auto.csr $(HAPROXY_DEV_DIR)/auto.crt
	@if [ ! -f $(HAPROXY_DEV_DIR)/user.pem ]; then \
		cp $(HAPROXY_DEV_DIR)/auto.pem $(HAPROXY_DEV_DIR)/user.pem; \
	fi
	@sed \
		-e 's|/opt/zato/env/qs-1/blocked-paths.txt|$(HOME)/env/qs-1/blocked-paths.txt|g' \
		-e 's|bind 0.0.0.0:$${Zato_Port_MLLP}$$|&\n    bind 0.0.0.0:$${Zato_Port_MLLP_SSL} ssl crt $(HAPROXY_DEV_DIR)/user.pem|' \
		$(HAPROXY_CFG) > $(HAPROXY_DEV_DIR)/haproxy.cfg
	Zato_Port_Server=$(Zato_Port_Server) \
	Zato_Server_Backend_Address=127.0.0.1:$(Zato_Port_Server) \
	Zato_Port_Dashboard=$(Zato_Port_Dashboard) \
	Zato_Port_API_Portal=$(Zato_Port_API_Portal) \
	Zato_Port_Load_Balancer=$(Zato_Port_Load_Balancer) \
	Zato_Port_MLLP=$(Zato_Port_MLLP) \
	Zato_Port_MLLP_SSL=$(Zato_Port_MLLP_SSL) \
	Zato_HL7_MLLP_Port=$(Zato_HL7_MLLP_Port) \
	Zato_Load_Balancer_Stats_Password=dev \
	Zato_Load_Balancer_Metrics_Password=dev \
	haproxy -W -d -f $(HAPROXY_DEV_DIR)/haproxy.cfg

dev:
	$$Zato_Dev_Prefix -t dashboard -- bash -c 'make -C $(CURDIR) dashboard; exec bash -i'
	$$Zato_Dev_Prefix -t server -- bash -c 'make -C $(CURDIR) server; exec bash -i'
	$$Zato_Dev_Prefix -t scheduler -- bash -c 'make -C $(CURDIR) scheduler; exec bash -i'
	$$Zato_Dev_Prefix -t listener -- bash -c 'make -C $(CURDIR) listener; exec bash -i'
	$$Zato_Dev_Prefix -t on-prem-gateway-hub -- bash -c 'make -C $(CURDIR) on-prem-gateway-hub; exec bash -i'
	$(MAKE) haproxy

# ############################################################################
# Install targets
# ############################################################################

install:
	@if [ -z "$(MAKEOVERRIDES)" ]; then \
		$(CURDIR)/code/install.sh; \
	else \
		$(CURDIR)/code/support-linux/bin/uv pip install --upgrade --python $(CURDIR)/code/bin/python $(MAKEOVERRIDES); \
	fi

install-fhir-converter: ## Build the C-CDA to FHIR converter from source and install it next to the Python binary.
	$(CURDIR)/../../zato-docker/build-scripts/08d-install-fhir-converter.sh $(CURDIR)/code/bin/fhir-converter

health-install: ## Install health deps and build.
	@if [ -z "$(Zato_Health)" ]; then echo "ERROR: Zato_Health_Root is not set"; exit 1; fi
	$(MAKE) -C $(Zato_Health) install

server-install: server-build

ipc-install: ipc-build

kafka-install: kafka-build

scheduler-install: scheduler-build

ha-node-install: ha-node-build

io-install: io-build

common-core-install: common-core-build

pg-wire-install: pg-wire-build

queue-bridge-install: queue-bridge-build

# ############################################################################
# Clean targets
# ############################################################################

clean:
	$(CURDIR)/code/clean.sh

health-clean: ## Clean health build artifacts and zato-libs entries.
	@if [ -z "$(Zato_Health)" ]; then echo "ERROR: Zato_Health_Root is not set"; exit 1; fi
	$(MAKE) -C $(Zato_Health) clean

# ############################################################################
# QA and tooling
# ############################################################################

qa-reqs-install:
	$(CURDIR)/code/support-linux/bin/uv pip install --python $(ZATO_PY) -r $(CURDIR)/code/qa-requirements.txt
# The runtime pins come last so anything the QA install had to move is put back
	$(CURDIR)/code/support-linux/bin/uv pip install --python $(ZATO_PY) -r $(CURDIR)/code/requirements.txt
	cp -r $(CURDIR)/code/patches/. $(SITE_PACKAGES)/
	$(MAKE) ty-install

ty-install: ## Build ty from Zato_Ty_Root and install it over the ty of qa-requirements.txt.
	@if [ -z "$(Zato_Ty)" ]; then echo "ERROR: Zato_Ty_Root is not set"; exit 1; fi
	$(LOAD_CARGO_ENV) && cd $(Zato_Ty)/ruff && cargo build --release --target-dir $(Zato_Ty)/ruff/target -p ty --bin ty
	install -m 755 $(Zato_Ty)/ruff/target/release/ty $(TY)

unify:
	mkdir -p $(SITE_PACKAGES)/lib2to3/pgen2
	printf 'def detect_encoding(readline):\n    return ("utf-8", [])\n' > $(SITE_PACKAGES)/lib2to3/pgen2/tokenize.py
	touch $(SITE_PACKAGES)/lib2to3/__init__.py
	touch $(SITE_PACKAGES)/lib2to3/pgen2/__init__.py
	python3 $(CURDIR)/code/util/unify.py

ruff:
	$(RUFF) check $(CURDIR)/code

# The ruff rules that cover the implicit string concatenation checks of type checkers, which ty has no rule for
Zato_Ty_Ruff_Rules := ISC001,ISC002

# Every Python path with configured type checks
Zato_Ty_Paths := \
	zato-common/src/zato/hl7v2/ \
	zato-common/src/zato/common/hl7/fhir/fields.py \
	zato-common/src/zato/common/pubsub/outgoing.py \
	zato-common/src/zato/common/pubsub/sql/ \
	zato-server/src/zato/server/connection/outgoing_delivery/ \
	zato-server/src/zato/server/base/config_manager/outgoing_queues.py \
	zato-server/src/zato/server/generic/api/outconn_hl7_fhir.py \
	zato-server/src/zato/server/service/internal/pubsub/outgoing.py

# Every first-party Python tree
Zato_Ty_All_Paths := \
	zato-cli/src \
	zato-client/src \
	zato-common/src \
	zato-distlock/src \
	zato-openapi/src \
	zato-server/src \
	zato-web-admin/src \
	util/

ty:
	@echo "Running every configured Python type check from $(CURDIR)/code"
	cd $(CURDIR)/code && env -u PYTHONPATH $(TY) check $(Zato_Ty_Paths)
	cd $(CURDIR)/code && $(RUFF) check --select $(Zato_Ty_Ruff_Rules) $(Zato_Ty_Paths)

ty-all:
	@echo "Running Python type checks on every first-party tree from $(CURDIR)/code"
	cd $(CURDIR)/code && env -u PYTHONPATH $(TY) check $(Zato_Ty_All_Paths)
	cd $(CURDIR)/code && $(RUFF) check --select $(Zato_Ty_Ruff_Rules) $(Zato_Ty_All_Paths)

CYCLONEDX_BOM_VERSION := 7.3.0

sbom: ## Generate a CycloneDX SBOM of the Python environment.
	@echo ">>> Generating CycloneDX SBOM (cyclonedx-bom $(CYCLONEDX_BOM_VERSION))"
	mkdir -p $(CURDIR)/sbom
	$(CURDIR)/code/support-linux/bin/uvx --from cyclonedx-bom==$(CYCLONEDX_BOM_VERSION) cyclonedx-py environment \
		$(CURDIR)/code/bin/python \
		--output-format json \
		--spec-version 1.6 \
		--mc-type application \
		--output-file $(CURDIR)/sbom/zato.cdx.json
# Locally installed packages carry file:// distribution URLs that expose build machine paths
	@$(CURDIR)/code/bin/python -c "\
	import json; \
	path = '$(CURDIR)/sbom/zato.cdx.json'; \
	sbom = json.load(open(path)); \
	strip = lambda item: item | {'externalReferences': [elem for elem in item['externalReferences'] if not elem['url'].startswith('file://')]}; \
	sbom['components'] = [strip(item) if 'externalReferences' in item else item for item in sbom['components']]; \
	json.dump(sbom, open(path, 'w'), indent=2); \
	components = sbom['components']; \
	suffix = 'component' if len(components) == 1 else 'components'; \
	print(f'>>> Wrote {path} ({len(components)} {suffix})'); \
	"

scalar-update: ## Re-download the Scalar bundle pinned in zato-openapi/package.json into the portal's static directory.
	version=$$($(ZATO_PY) -c "import json; print(json.load(open('$(SCALAR_PACKAGE_JSON)'))['dependencies']['@scalar/api-reference'])") && \
	echo ">>> Downloading @scalar/api-reference@$$version" && \
	curl -fL https://cdn.jsdelivr.net/npm/@scalar/api-reference@$$version/dist/browser/standalone.min.js -o $(SCALAR_BUNDLE) && \
	echo ">>> Wrote $(SCALAR_BUNDLE)"

themes: ## Regenerate the webapp UI kit's theme css files, themes-index.js and themes.html from the sources in themes-in/.
	$(ZATO_PY) -m zato.common.webapp.ui.themes
# The generated theme files are css like any other, so prettier has the last word on their shape
	$(MAKE) css

# Where the rule engine's css lives - the webapp UI kit and the rule engine screens built on it.
# Files are discovered under this root rather than listed, so a new stylesheet is formatted
# the moment it is added, and anything under a vendor directory is left exactly as it was shipped.
CSS_ROOTS := \
	$(CURDIR)/code/zato-common/src/zato/common/webapp/ui/static

PRETTIER_VERSION := 3.6.2
PRETTIER_CONFIG  := $(CURDIR)/code/.prettierrc

css: ## Format every rule engine css file with prettier - the webapp UI kit and the rule engine screens, vendored files untouched.
	files=$$(find $(CSS_ROOTS) -type d -name vendor -prune -o -type f -name '*.css' -print | sort); \
	if [ -z "$$files" ]; then echo "No css found under $(CSS_ROOTS)"; exit 1; fi; \
	npx --yes prettier@$(PRETTIER_VERSION) --config $(PRETTIER_CONFIG) --write $$files

help:
	grep -hE '^[a-zA-Z0-9_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  %-32s %s\n", $$1, $$2}'

# ############################################################################
# Server management
# ############################################################################

update:
	$(ZATO_PY) $(CURDIR)/code/zato-common/src/zato/common/util/updates_cli.py

cron-update:
	/opt/zato/current/bin/py $(CURDIR)/code/zato-common/src/zato/common/util/updates_cron.py

update-on-prem-gateway:
	/opt/zato/current/bin/py $(CURDIR)/code/zato-common/src/zato/common/util/on_prem_gateway.py

analytics: ## Aggregate new audit log events into the analytics store.
	$(CURDIR)/code/bin/zato analytics rollup --verbose

stop-server:
	$(ZATO_PY) $(CURDIR)/code/zato-common/src/zato/common/util/component_cli.py stop-server

restart-server-with-scheduler:
	$(ZATO_PY) $(CURDIR)/code/zato-common/src/zato/common/util/component_cli.py restart-server

restart-server:
	$(ZATO_PY) $(CURDIR)/code/zato-common/src/zato/common/util/component_cli.py restart-server

stop-dashboard:
	$(ZATO_PY) $(CURDIR)/code/zato-common/src/zato/common/util/component_cli.py stop-dashboard

restart-dashboard:
	$(ZATO_PY) $(CURDIR)/code/zato-common/src/zato/common/util/component_cli.py restart-dashboard

# ############################################################################
# Static analysis of the health repository
# ############################################################################

health-ruff: ## Run ruff inside the health repo.
	@if [ -z "$(Zato_Health)" ]; then echo "ERROR: Zato_Health_Root is not set"; exit 1; fi
	$(MAKE) -C $(Zato_Health) ruff

health-clippy: ## Run clippy inside the health repo.
	@if [ -z "$(Zato_Health)" ]; then echo "ERROR: Zato_Health_Root is not set"; exit 1; fi
	$(MAKE) -C $(Zato_Health) clippy

# ############################################################################
# HL7 dev targets - HAProxy in debug mode on dev ports
# ############################################################################

HAPROXY_CFG     := $(CURDIR)/code/zato-common/src/zato/common/pubsub/server/haproxy.cfg
HAPROXY_DEV_DIR := /tmp/zato-haproxy-dev

HL7_DEV_DIR           := /tmp/zato-hl7-dev
HL7_DEV_FRONTEND_PORT := 21223
HL7_DEV_REST_PORT     := 27010
HL7_DEV_MLLP_PORT     := 21312
HL7_DEV_DASH_PORT     := 28183
HL7_DEV_PORTAL_PORT   := 28185
HL7_DEV_STATS_PORT    := 28404

# The configuration file the container ships with reads every port from the environment,
# so a dev run supplies the same values the image's own defaults use
Zato_Port_Server ?= 17010
Zato_Port_Dashboard ?= 8183
Zato_Port_API_Portal ?= 8185
Zato_Port_Load_Balancer ?= 11223
Zato_Port_MLLP ?= 11553
Zato_Port_MLLP_SSL ?= 11554

# The same variables and defaults the containers read, per /docs/admin/security/ssl
Zato_SSL_Subject ?= /C=US/ST=State/L=City/O=Organization/CN=localhost
Zato_SSL_Subject_Alt_Name ?= subjectAltName=DNS:localhost,IP:127.0.0.1
Zato_SSL_Cert_Days ?= 3650
Zato_SSL_Key_Algorithm ?= ecdsa
Zato_SSL_Key_Size ?= 4096

# Where the server's own MLLP listener sits on loopback, which is what the MLLP backend points at
Zato_HL7_MLLP_Port ?= 31312

hl7-haproxy: ## Start HAProxy in full debug mode on dev ports.
	@echo ">>> Starting HAProxy in debug mode (frontend=$(HL7_DEV_FRONTEND_PORT), REST=$(HL7_DEV_REST_PORT), MLLP=$(HL7_DEV_MLLP_PORT))"
	@mkdir -p $(HL7_DEV_DIR)
	@touch $(HL7_DEV_DIR)/blocked-paths.txt
	@sed \
		-e 's|/opt/zato/env/qs-1/blocked-paths.txt|$(HL7_DEV_DIR)/blocked-paths.txt|g' \
		-e 's|0.0.0.0:|127.0.0.1:|g' \
		-e 's|127.0.0.1:8182|127.0.0.1:$(HL7_DEV_DASH_PORT)|g' \
		-e 's|\*:8404|127.0.0.1:$(HL7_DEV_STATS_PORT)|g' \
		$(HAPROXY_CFG) > $(HL7_DEV_DIR)/haproxy.cfg
	Zato_Port_Server=$(HL7_DEV_REST_PORT) \
	Zato_Server_Backend_Address=127.0.0.1:$(HL7_DEV_REST_PORT) \
	Zato_Port_Dashboard=$(HL7_DEV_DASH_PORT) \
	Zato_Port_API_Portal=$(HL7_DEV_PORTAL_PORT) \
	Zato_Port_Load_Balancer=$(HL7_DEV_FRONTEND_PORT) \
	Zato_Port_MLLP=$(HL7_DEV_MLLP_PORT) \
	Zato_Load_Balancer_Stats_Password=dev \
	Zato_Load_Balancer_Metrics_Password=dev \
	haproxy -d -f $(HL7_DEV_DIR)/haproxy.cfg

# ----------------------------------------------------------------------------
# The targets of the repositories linked to this installation, one makefile for each in links/.
include $(wildcard $(CURDIR)/links/*.mk)
