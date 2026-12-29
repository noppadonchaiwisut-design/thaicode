# ClusterFuzzLite Readiness Dockerfile for ThaiCode v2.1.0 (DR-V21-07)
# NOTE: Do NOT enable cflite_build.yml on Private repos on Free Tier quotas;
# activate when migrating ThaiCode to a Public repository / OSS-Fuzz.
FROM gcr.io/oss-fuzz-base/base-builder-rust:latest

WORKDIR $SRC/thaicode
COPY . $SRC/thaicode
COPY packaging/ci/.clusterfuzzlite/build.sh $SRC/build.sh
RUN chmod +x $SRC/build.sh
