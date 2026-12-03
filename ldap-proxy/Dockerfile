FROM debian:12-slim
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    slapd ldap-utils sasl2-bin libsasl2-modules libsasl2-modules-ldap \
    ca-certificates openssl tini python3 util-linux && rm -rf /var/lib/apt/lists/*
COPY mailproxy.schema /etc/ldap/schema/mailproxy.schema
COPY render.py /usr/local/libexec/render-proxy.py
COPY entrypoint.sh /usr/local/bin/bridge-proxy-entrypoint
RUN chmod 0755 /usr/local/bin/bridge-proxy-entrypoint && mkdir -p /data
EXPOSE 1636
ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/bridge-proxy-entrypoint"]
