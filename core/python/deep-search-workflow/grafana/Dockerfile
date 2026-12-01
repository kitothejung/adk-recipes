FROM grafana/grafana:13.3.2
USER root
RUN grafana cli plugins install googlecloud-trace-datasource 1.4.0 \
    && grafana cli plugins install googlecloud-logging-datasource 1.9.0 \
    && chown -R 472:472 /var/lib/grafana/plugins
COPY grafana/provisioning /etc/grafana/provisioning
COPY docs/grafana-dashboard.json /var/lib/grafana/dashboards/deep-search-workflow.json
RUN chown -R 472:472 /etc/grafana/provisioning /var/lib/grafana/dashboards
USER grafana
