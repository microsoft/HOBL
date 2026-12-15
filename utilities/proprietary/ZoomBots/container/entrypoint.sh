#!/usr/bin/env bash
set -euo pipefail

generate_jwt() {
  python3 - <<'PY'
import base64
import hashlib
import hmac
import json
import os
import sys
import time


def _encode(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def generate_token():
    required = (
        "ZOOM_MEETING_SDK_KEY",
        "ZOOM_MEETING_SDK_SECRET",
        "ZOOM_MEETING_NUMBER",
    )
    missing = [name for name in required if not os.environ.get(name, "").strip()]
    if missing:
        raise ValueError("Missing required environment variables: " + ", ".join(missing))

    try:
        role = int(os.environ.get("ZOOM_MEETING_ROLE", "0"))
        lifetime = int(os.environ.get("ZOOM_JWT_EXP_SECONDS", "3600"))
    except ValueError:
        raise ValueError("ZOOM_MEETING_ROLE and ZOOM_JWT_EXP_SECONDS must be integers") from None
    if role not in (0, 1):
        raise ValueError("ZOOM_MEETING_ROLE must be 0 (participant) or 1 (host)")
    if not 1800 <= lifetime <= 172800:
        raise ValueError("ZOOM_JWT_EXP_SECONDS must be between 1800 and 172800")

    now = int(time.time())
    key = os.environ["ZOOM_MEETING_SDK_KEY"]
    payload = {
        "appKey": key,
        "sdkKey": key,
        "mn": os.environ["ZOOM_MEETING_NUMBER"],
        "role": role,
        "iat": now,
        "exp": now + lifetime,
        "tokenExp": now + lifetime,
    }
    header = _encode(json.dumps({"alg": "HS256", "typ": "JWT"}).encode("utf-8"))
    claims = _encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = (header + "." + claims).encode("ascii")
    signature = hmac.new(
        os.environ["ZOOM_MEETING_SDK_SECRET"].encode("utf-8"),
        signing_input,
        hashlib.sha256,
    ).digest()
    return header + "." + claims + "." + _encode(signature)


if __name__ == "__main__":
    try:
        print(generate_token())
    except ValueError as error:
        sys.exit("JWT generation failed: " + str(error))
PY
}

if [[ "${1:-}" == --generate-jwt ]]; then
  generate_jwt
  exit 0
fi

if [[ -z "${ZOOM_SDK_JWT:-}" ]]; then
  ZOOM_SDK_JWT="$(generate_jwt)"
  export ZOOM_SDK_JWT
fi

: "${ZOOM_LINUX_SDK_ROOT:=/app/runtime}"

if [[ ! -e "${ZOOM_LINUX_SDK_ROOT}/libmeetingsdk.so.1" || ! -s "${ZOOM_LINUX_SDK_ROOT}/libmeetingsdk.so.1" ]]; then
  ln -sf "${ZOOM_LINUX_SDK_ROOT}/libmeetingsdk.so" "${ZOOM_LINUX_SDK_ROOT}/libmeetingsdk.so.1"
fi

export LD_LIBRARY_PATH="${ZOOM_LINUX_SDK_ROOT}:${ZOOM_LINUX_SDK_ROOT}/qt_libs/Qt/lib:${LD_LIBRARY_PATH:-}"
export QT_PLUGIN_PATH="${QT_PLUGIN_PATH:-${ZOOM_LINUX_SDK_ROOT}/qt_libs/Qt/plugins}"
export QML2_IMPORT_PATH="${QML2_IMPORT_PATH:-${ZOOM_LINUX_SDK_ROOT}/qt_libs/Qt/qml}"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/tmp/xdg-runtime}"
mkdir -p "$XDG_RUNTIME_DIR"
chmod 700 "$XDG_RUNTIME_DIR"

XVFB_DISPLAY=:99
XVFB_AUTH_FILE=/tmp/.Xauthority
rm -f /tmp/.X99-lock
touch "$XVFB_AUTH_FILE"
xauth -f "$XVFB_AUTH_FILE" add "$XVFB_DISPLAY" . "$(mcookie)"
Xvfb "$XVFB_DISPLAY" -screen 0 1280x720x24 -nolisten tcp -auth "$XVFB_AUTH_FILE" &
XVFB_PID=$!
trap 'kill "$XVFB_PID" >/dev/null 2>&1 || true' EXIT

for _ in $(seq 1 50); do
  if [[ -S /tmp/.X11-unix/X99 ]]; then
    break
  fi
  sleep 0.1
done
if [[ ! -S /tmp/.X11-unix/X99 ]] || ! kill -0 "$XVFB_PID" 2>/dev/null; then
  echo "Xvfb did not become ready." >&2
  exit 1
fi

export DISPLAY="$XVFB_DISPLAY"
export XAUTHORITY="$XVFB_AUTH_FILE"

pulseaudio --start --exit-idle-time=-1 --daemon --log-target=stderr
export PULSE_SERVER="unix:${XDG_RUNTIME_DIR}/pulse/native"
pactl load-module module-null-sink sink_name=virtual_sink sink_properties=device.description=VirtualSink
pactl set-default-sink virtual_sink
pactl set-default-source virtual_sink.monitor

export ZOOM_TEST_AUDIO_WAV_FILE="${ZOOM_TEST_AUDIO_WAV_FILE:-/app/media/recorded_audio.wav}"
export ZOOM_TEST_VIDEO_I420_FILE="${ZOOM_TEST_VIDEO_I420_FILE:-/app/media/recorded_video.i420}"
export ZOOM_SCREEN_NAME="${ZOOM_SCREEN_NAME:-Bot-$(hostname)}"

cd "$ZOOM_LINUX_SDK_ROOT"
exec /app/runtime/zoom_linux_bot