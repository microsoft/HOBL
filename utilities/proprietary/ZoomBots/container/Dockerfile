FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive
ENV LANG=C.UTF-8
ENV LC_ALL=C.UTF-8
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       ca-certificates \
       libatomic1 \
       libdbus-1-3 \
       libdrm2 \
       libegl1 \
       libfontconfig1 \
       libfreetype6 \
       libgbm1 \
       libglib2.0-0 \
       libgl1 \
       libx11-6 \
       libxcb-cursor0 \
       libxcb-icccm4 \
       libxcb-image0 \
       libxcb-keysyms1 \
       libxcb-randr0 \
       libxcb-shape0 \
       libxcb-shm0 \
       libxcb-xkb1 \
       libxcb-xfixes0 \
       libxcb-xtest0 \
       libxcb1 \
       libxfixes3 \
       libxkbcommon0 \
       libxkbcommon-x11-0 \
       pciutils \
       pulseaudio \
       python3 \
       xauth \
       xvfb \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY runtime /app/runtime
COPY media /app/media
COPY container/entrypoint.sh /app/entrypoint.sh

RUN sed -i 's/\r$//' /app/entrypoint.sh \
    && chmod +x /app/entrypoint.sh /app/runtime/zoom_linux_bot \
    && ln -sf /app/runtime/libmeetingsdk.so /app/runtime/libmeetingsdk.so.1

ENV ZOOM_LINUX_SDK_ROOT=/app/runtime
ENV QT_PLUGIN_PATH=/app/runtime/qt_libs/Qt/plugins
ENV QML2_IMPORT_PATH=/app/runtime/qt_libs/Qt/qml

ENTRYPOINT ["/app/entrypoint.sh"]