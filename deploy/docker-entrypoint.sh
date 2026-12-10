#!/bin/sh
# bookoasis_assistant 도커 시작: root로 시작해 /data·.env 소유자만 맞춘 뒤 PUID:PGID(기본 1000:1000)로 내려가 실행한다.
#   PUID=0이면 예전처럼 root로 실행 (저장 경로·rclone 마운트 권한을 맞추기 어려울 때)
#   compose의 user:로 처음부터 다른 사용자로 띄웠으면 아무것도 바꾸지 않고 그대로 실행
set -e
PUID="${PUID:-1000}"
PGID="${PGID:-1000}"
DATA="${DATA_DIR:-/data}"
ENV_FILE="${GDW_ENV_FILE:-/app/.env}"

if [ "$(id -u)" != "0" ] || [ "$PUID" = "0" ]; then
    exec "$@"
fi
case "$PUID$PGID" in *[!0-9]*) echo "bookoasis_assistant: PUID/PGID는 숫자여야 합니다 ($PUID/$PGID)" >&2; exit 1 ;; esac

mkdir -p "$DATA"
if [ "$(stat -c %u "$DATA")" != "$PUID" ]; then   # 예전(root로 돌던) 데이터: 처음 한 번만 소유자를 바꾼다
    echo "bookoasis_assistant: $DATA 소유자를 $PUID:$PGID로 바꿉니다 (root로 돌던 예전 데이터 - 처음 한 번)"
    chown -R "$PUID:$PGID" "$DATA"
fi
[ -e "$ENV_FILE" ] || touch "$ENV_FILE"   # 화면에서 저장하면 이 파일에 쓴다 (제자리 쓰기라 파일만 쓸 수 있으면 됨)
chown "$PUID:$PGID" "$ENV_FILE" 2>/dev/null || echo "bookoasis_assistant: $ENV_FILE 소유자를 바꾸지 못했습니다 - 화면에서 설정 저장이 안 될 수 있습니다" >&2
mkdir -p "$DATA/home"
chown "$PUID:$PGID" "$DATA/home"

as_user() { setpriv --reuid="$PUID" --regid="$PGID" --clear-groups "$@"; }

# .env에 적은 저장 경로·임시 폴더·rclone.conf 폴더에 이 사용자가 쓸 수 있는지 (못 쓰면 받기·토큰 갱신이 실패한다)
env_val() { sed -n "s/^[[:space:]]*$1[[:space:]]*=[[:space:]]*//p" "$ENV_FILE" 2>/dev/null | tail -n 1 | sed 's/[[:space:]][[:space:]]*#.*$//; s/[[:space:]]*$//; s/^["'\'']//; s/["'\'']$//'; }
for key in WTM_DOWNLOAD_ROOT WTM_KAKAO_DOWNLOAD_ROOT WTM_KAKAO_NOVEL_DOWNLOAD_ROOT WTM_TEMP_DOWNLOAD_ROOT BRUNCH_DOWNLOAD_ROOT RCLONE_CONFIG; do
    val="$(env_val "$key")"
    [ -n "$val" ] || continue
    dir="$val"
    [ "$key" = "RCLONE_CONFIG" ] && dir="$(dirname "$val")"
    [ -d "$dir" ] || continue
    if ! as_user test -w "$dir"; then
        echo "bookoasis_assistant: 경고 - $key($dir)에 $PUID:$PGID 사용자가 쓸 수 없습니다. 그 폴더 주인을 맞추거나" \
             "(rclone 마운트면 --allow-other와 --uid/--gid), PUID/PGID를 그 폴더 주인으로, 또는 PUID=0(root)으로 실행하세요." >&2
    fi
done

export HOME="$DATA/home"
exec setpriv --reuid="$PUID" --regid="$PGID" --clear-groups --inh-caps=-all --bounding-set=-all --no-new-privs -- "$@"
