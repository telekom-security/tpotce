ARG LS_VER=9.5.4
FROM docker.elastic.co/logstash/logstash:${LS_VER}
ARG LS_VER
ENV LS_VER=${LS_VER}

USER root

COPY dist/entrypoint.sh /usr/local/bin/tpot-logstash-entrypoint.sh
COPY dist/logstash.yml /usr/share/logstash/config/logstash.yml
COPY dist/pipelines.yml /usr/share/logstash/config/pipelines.yml
COPY dist/pipeline/ /usr/share/logstash/pipeline/
COPY dist/sensor_heartbeat.rb /usr/share/logstash/pipeline/

# Logstash takes JVM flags from config/jvm.options only; an unknown -XX option would stop the JVM, so the
# build fails unless the JDK knows the trim flag as a product flag
RUN rm -f /usr/share/logstash/pipeline/logstash.conf && \
    microdnf install -y \
        bzip2 \
        wget && \
    microdnf clean all && \
    rm -rf /var/cache/dnf /var/cache/yum && \
    /usr/share/logstash/jdk/bin/java -XX:+PrintFlagsFinal -version | grep -q ' TrimNativeHeapInterval.*{product}' && \
    printf '\n# T-Pot: give freed native memory back to the system every 60 s\n-XX:TrimNativeHeapInterval=60000\n' \
        >> /usr/share/logstash/config/jvm.options && \
    chmod 755 /usr/local/bin/tpot-logstash-entrypoint.sh && \
    sed -i 's/^logstash:x:1000:1000:/logstash:x:2000:2000:/' /etc/passwd && \
    sed -i 's/^logstash:x:1000:/logstash:x:2000:/' /etc/group && \
    sed -i 's/^root:x:0:/root:x:0:logstash/' /etc/group && \
    [ "$(id -u logstash):$(id -g logstash)" = "2000:2000" ] && \
    chown -R logstash:logstash \
        /usr/share/logstash/config \
        /usr/share/logstash/data \
        /usr/share/logstash/pipeline

RUN --mount=type=bind,target=/mnt/build \
    set -e; \
    mkdir -p /etc/listbot; \
    cd /etc/listbot; \
    for archive in cve.yaml.bz2 iprep.yaml.bz2; do \
        if [ -f "/mnt/build/listbot/$archive" ]; then \
            echo "Using local listbot/$archive"; \
            cp "/mnt/build/listbot/$archive" "$archive"; \
        else \
            wget -nv --user-agent=listbot "https://listbot.sicherheitstacho.eu/$archive"; \
        fi; \
        bunzip2 "$archive"; \
    done; \
    chown -R logstash:logstash /etc/listbot

# Select settings at startup without rewriting pipelines.yml in the running container.
RUN cp -a /usr/share/logstash/config /usr/share/logstash/config-mobile
COPY dist/pipelines-mobile.yml /usr/share/logstash/config-mobile/pipelines.yml

HEALTHCHECK --retries=10 CMD test -f /tmp/tpot-waiting || curl -s -XGET 'http://127.0.0.1:9600'

USER logstash
CMD ["/usr/local/bin/tpot-logstash-entrypoint.sh"]
