# llama.cpp sidecar: the pinned upstream server image plus the Ubuntu security fixes it lacks.
# Only these packages are upgraded; the entrypoint, command, user and health check are inherited
# unchanged from the base. Keep the digest equal to LLAMA_INDEX in scripts/delivery_inventory.py
# (tests/test_delivery.py enforces this). Exact pins fail the build visibly once Ubuntu supersedes them.
FROM ghcr.io/ggml-org/llama.cpp@sha256:e386dd5d4767f6494e321f8c8091264c38521ba8f13077c701b3e1c9623a5e60
RUN apt-get -o APT::Update::Error-Mode=any update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --only-upgrade --no-install-recommends \
        dbus=1.16.2-2ubuntu4.1 \
        dbus-bin=1.16.2-2ubuntu4.1 \
        dbus-daemon=1.16.2-2ubuntu4.1 \
        dbus-session-bus-common=1.16.2-2ubuntu4.1 \
        dbus-system-bus-common=1.16.2-2ubuntu4.1 \
        dbus-user-session=1.16.2-2ubuntu4.1 \
        libc-bin=2.43-2ubuntu2.8 \
        libc-gconv-modules-extra=2.43-2ubuntu2.8 \
        libc6=2.43-2ubuntu2.8 \
        libdbus-1-3=1.16.2-2ubuntu4.1 \
    && rm -rf /var/lib/apt/lists/*
