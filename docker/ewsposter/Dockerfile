# syntax=docker/dockerfile:1
FROM alpine:3.24
#
# The named ewsposter context is pinned in release/repos.json.
# Fixes go upstream as pull requests to telekom-security/ewsposter.
COPY --from=ewsposter --exclude=.git . /opt/ewsposter
#
# Include dist
COPY dist/ /root/dist/
#
# Install packages
RUN apk --no-cache -U upgrade && \
	apk --no-cache -U add \
		build-base \
		libffi-dev \
		libssl3 \
		openssl-dev \
		python3 \
		python3-dev \
		py3-cffi \
		py3-cryptography \
		py3-ipaddress \
		py3-lxml \
		py3-mysqlclient \
		py3-openssl \
		py3-requests \
		py3-pip \
		py3-setuptools \
		py3-wheel \
		py3-xmltodict && \
	pip3 install --break-system-packages --upgrade pip && \
	pip3 install --break-system-packages --no-cache-dir \
			configparser \
			hpfeeds3 \
			influxdb \
			influxdb-client \
			xmljson && \
#
# Setup ewsposter
    mkdir -p /opt/ewsposter/spool /opt/ewsposter/log && \
#
# Setup user and groups
    addgroup -g 2000 ews && \
    adduser -S -H -u 2000 -D -g 2000 ews && \
    chown -R ews:ews /opt/ewsposter && \
#
# Supply config and entrypoint.sh
    mv /root/dist/ews.cfg /opt/ewsposter/ && \
    mv /root/dist/entrypoint.sh /usr/bin/ && \
    chmod 755 /usr/bin/entrypoint.sh && \
#
# Clean up
    apk del build-base \
		openssl-dev \
		python3-dev \
		py-setuptools && \
	rm -rf /root/* /var/cache/apk/*
#
# Run ewsposter
STOPSIGNAL SIGINT
USER ews:ews
CMD /usr/bin/entrypoint.sh
