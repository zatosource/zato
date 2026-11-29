# The image of the containers that run the test goals of the Makefile under the Sysbox runtime. Each container has
# its own Docker daemon, Redis server, network namespace and /tmp, and a copy-on-write view of the home directory
# of the host user, which contains the repository and its virtual environment.
FROM ubuntu:noble

ARG Zato_Runner_Kubectl_Version=v1.35.11
ARG Zato_Runner_Helm_Version=v4.3.2

ENV DEBIAN_FRONTEND=noninteractive \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt

# The packages of code/_install-deb.sh, the interpreter that the virtual environment links to,
# the tools that the suites invoke and the system libraries of the Playwright browsers.
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        build-essential ca-certificates cmake curl git gnupg haproxy iproute2 iptables jq kmod \
        libffi-dev libkrb5-dev libldap2-dev libpq-dev libsasl2-dev libssl-dev libxml2-dev libxslt1-dev libyaml-dev \
        lsb-release make openjdk-25-jdk-headless openssl postgresql-client procps python3.12 python3.12-dev \
        redis-server rsync socat sudo tzdata unzip util-linux xz-utils \
        fonts-liberation libasound2t64 libatk-bridge2.0-0t64 libatk1.0-0t64 libatspi2.0-0t64 libcairo2 \
        libcups2t64 libdbus-1-3 libdrm2 libgbm1 libnspr4 libnss3 libpango-1.0-0 libxcomposite1 libxdamage1 \
        libxfixes3 libxkbcommon0 libxrandr2 && \
    ln -sf /usr/sbin/haproxy /usr/bin/haproxy && \
    rm -rf /var/lib/apt/lists/*

# Docker Engine and Node.js from the repositories of their vendors
RUN install -m 0755 -d /etc/apt/keyrings && \
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc && \
    echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu noble stable" \
        > /etc/apt/sources.list.d/docker.list && \
    curl -fsSL https://deb.nodesource.com/gpgkey/nodesource-repo.gpg.key | gpg --dearmor -o /etc/apt/keyrings/nodesource.gpg && \
    echo "deb [signed-by=/etc/apt/keyrings/nodesource.gpg] https://deb.nodesource.com/node_22.x nodistro main" \
        > /etc/apt/sources.list.d/nodesource.list && \
    apt-get update && \
    apt-get install -y --no-install-recommends \
        containerd.io docker-buildx-plugin docker-ce docker-ce-cli docker-compose-plugin nodejs && \
    rm -rf /var/lib/apt/lists/*

# The Kubernetes clients of the suites that run kind clusters
RUN curl -fsSL -o /usr/local/bin/kubectl \
        https://dl.k8s.io/release/${Zato_Runner_Kubectl_Version}/bin/linux/amd64/kubectl && \
    chmod 0755 /usr/local/bin/kubectl && \
    curl -fsSL https://get.helm.sh/helm-${Zato_Runner_Helm_Version}-linux-amd64.tar.gz \
        | tar -xz -C /usr/local/bin --strip-components=1 linux-amd64/helm

# The entrypoint creates the account of the host user, whose identifiers the ubuntu account would otherwise hold.
RUN userdel --remove ubuntu

COPY entrypoint.sh /usr/local/bin/zato-runner-entrypoint.sh

ENTRYPOINT ["/usr/local/bin/zato-runner-entrypoint.sh"]
