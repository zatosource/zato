PROMETHEUS_PORT := 9090

PROMETHEUS_DATA_DIR := ./data/prometheus

.PHONY: clean prometheus test-server status

prometheus:
	@rm -rf $(PROMETHEUS_DATA_DIR)
	@mkdir -p $(PROMETHEUS_DATA_DIR)
	prometheus --config.file=./prometheus/prometheus.yml \
		--storage.tsdb.path=$(PROMETHEUS_DATA_DIR) \
		--web.listen-address=:$(PROMETHEUS_PORT) \
		--web.enable-lifecycle \
		--storage.tsdb.retention.time=1h

test-server:
	py test_server.py --port 8080

clean:
	@rm -rf ./data/* conf public

status:
	@ps aux | grep -E "(prometheus|test_server)" | grep -v grep || echo "No services running"
