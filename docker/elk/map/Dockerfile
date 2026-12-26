# syntax=docker/dockerfile:1
FROM alpine:3.24
#
# The named map context is pinned in release/repos.json.
COPY --from=map --exclude=.git . /opt/t-pot-attack-map
#
# Install packages
# Application/tool dependencies are exact-pinned (requirements.txt, tools/basemap.lock);
# Alpine OS packages are intentionally refreshed within the pinned 3.24 channel at image build.
# No floating pip: Alpine 3.24's py3-pip installs the pinned wheels as-is.
RUN cd /opt/t-pot-attack-map && mv DataServer.py DataServer_v2.py && \
    apk --no-cache -U upgrade && \
    apk --no-cache -U add \
		build-base \
		curl \
		libcap \
		py3-pip \
		python3 \
		python3-dev \
		tzdata && \
#
# Fetch the pinned basemap artefact (immutable release asset, SHA-256 verified
# against tools/basemap.lock; --check turns a partial download into a build
# failure). Runs BEFORE chown so the artefact is owned by map:map.
    sh tools/fetch_basemap.sh && \
    sh tools/fetch_basemap.sh --check && \
    pip3 install --break-system-packages -r requirements.txt && \
    setcap cap_net_bind_service=+ep $(readlink -f $(type -P python3)) && \
#
# Setup user, groups and configs
    addgroup -g 2000 map && \
    adduser -S -H -s /bin/ash -u 2000 -D -g 2000 map && \
    chown map:map -R /opt/t-pot-attack-map && \
#
# Clean up
    apk del --purge build-base \
		curl \
		python3-dev && \
    rm -rf /root/* /var/cache/apk/*
#
# Start T-Pot-Attack-Map
ENV TZ=UTC
STOPSIGNAL SIGINT
USER map:map
WORKDIR /opt/t-pot-attack-map
# AttackMapServer binds loopback by default (4.0.0 security hardening);
# inside the container it must listen on the docker network for nginx.
CMD ["/bin/sh", "-c", "case \"$MAP_COMMAND\" in AttackMapServer*) exec /usr/bin/python3 $MAP_COMMAND --host 0.0.0.0 ;; *) exec /usr/bin/python3 $MAP_COMMAND ;; esac"]
