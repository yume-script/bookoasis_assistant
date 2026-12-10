# rclone은 공식 이미지에서 실행 파일만 가져온다 - 버전과 다이제스트를 고정 (예전처럼 설치 스크립트를 그때그때 받아 실행하지 않는다).
# 올릴 때: RCLONE_IMAGE의 태그와 @sha256:… 를 함께 바꾼다 (docker buildx imagetools inspect rclone/rclone:<버전>)
ARG RCLONE_IMAGE=rclone/rclone:1.76.1@sha256:62dae32d3bf7a5d665b6bdb184ae8a154f94a4ef3481de0172d9f25768166134
FROM ${RCLONE_IMAGE} AS rclone

FROM python:3.12-slim

# rclone (VFS 새로고침·토큰 갱신). setpriv(util-linux)로 root가 아닌 사용자로 내려간다.
# (ffmpeg·한글 글꼴은 텔레그램 자동 올리기용이었음 - 따로 설치하는 tgup으로 옮김)
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates tzdata \
    && rm -rf /var/lib/apt/lists/*
COPY --from=rclone /usr/local/bin/rclone /usr/bin/rclone

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN chmod 0755 /app/deploy/docker-entrypoint.sh

# PUID/PGID: 실제로 돌 사용자 (기본 1000:1000, 0이면 root). /data와 .env는 시작할 때 이 사용자 것으로 맞춘다
ENV DATA_DIR=/data WEB_HOST=0.0.0.0 WEB_PORT=5931 PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PUID=1000 PGID=1000
VOLUME ["/data"]
EXPOSE 5931
STOPSIGNAL SIGTERM
ENTRYPOINT ["/app/deploy/docker-entrypoint.sh"]
CMD ["python", "app.py"]
