ARG ALPINE_VERSION=3.24

FROM alpine:${ALPINE_VERSION} AS assets
#
# Include dist and prepare final assets
COPY dist/ /work/dist/
RUN mkdir -p /out/var/lib/nginx/html /out/etc/nginx/conf.d && \
    cd /work/dist/html/esvue && \
    sha256sum -c esvue.tgz.sha256 && \
    cd /work/dist/html/cyberchef && \
    sha256sum -c cyberchef.tgz.sha256 && \
    cp -R /work/dist/html/* /out/var/lib/nginx/html/ && \
    cd /out/var/lib/nginx/html/esvue && \
    tar xvfz esvue.tgz && \
    rm -f esvue.tgz && \
    cd /out/var/lib/nginx/html/cyberchef && \
    tar xvfz cyberchef.tgz && \
    rm -f cyberchef.tgz && \
    find /out/var/lib/nginx/html -type d -exec chmod 755 {} \; && \
    find /out/var/lib/nginx/html -type f -exec chmod 644 {} \; && \
    cp /work/dist/conf/nginx.conf /out/etc/nginx/ && \
    cp /work/dist/conf/tpotweb.conf /out/etc/nginx/conf.d/ && \
    cp /work/dist/conf/lsweb.conf /out/etc/nginx/conf.d/

FROM alpine:${ALPINE_VERSION}
#
# Install packages
RUN apk --no-cache -U upgrade && \
    apk --no-cache -U add \
      'nginx>=1.30.7-r0' \
      nginx-mod-http-brotli \
      nginx-mod-http-headers-more && \
    rm -rf /etc/nginx/conf.d/* /usr/share/nginx/html/*
# nginx initgroups() retains the existing worker identity and adds the host admin
# group for its read-only password binds. Only the master may traverse the TLS bind.
RUN addgroup -g 2000 tpot && addgroup nginx tpot && \
    mkdir -p /etc/nginx/master/cert && chmod 0700 /etc/nginx/master && \
    ln -s master/cert /etc/nginx/cert
#
## Add prepared web assets and Nginx / T-Pot specific configs
COPY --from=assets --chown=root:www-data /out/var/lib/nginx/html/ /var/lib/nginx/html/
COPY --from=assets /out/etc/nginx/nginx.conf /etc/nginx/nginx.conf
COPY --from=assets /out/etc/nginx/conf.d/tpotweb.conf /etc/nginx/conf.d/tpotweb.conf
COPY --from=assets /out/etc/nginx/conf.d/lsweb.conf /etc/nginx/conf.d/lsweb.conf
#
# Start nginx
CMD ["nginx", "-g", "daemon off;"]
