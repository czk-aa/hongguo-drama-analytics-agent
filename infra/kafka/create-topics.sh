#!/bin/sh
# 创建业务 topic（幂等：--if-not-exists，可反复执行）
# 分区数依据：行为流最大(12)、互动/传播次之(6)、订单量小(3)、告警低频(3)
set -eu

BROKER="${KAFKA_BROKER:-kafka:9092}"
KT="/opt/kafka/bin/kafka-topics.sh"

create_topic() {
  topic="$1"
  partitions="$2"
  retention_ms="$3"
  echo "[topics] create ${topic} partitions=${partitions}"
  "$KT" --bootstrap-server "$BROKER" \
        --create --if-not-exists \
        --topic "$topic" \
        --partitions "$partitions" \
        --replication-factor 1 \
        --config "retention.ms=${retention_ms}"
}

create_topic dwd_play_event  12 259200000
create_topic dwd_interaction  6 259200000
create_topic dwd_pay_order    3 604800000
create_topic ods_spread       6 259200000
create_topic alert_event      3 604800000

echo "[topics] done:"
"$KT" --bootstrap-server "$BROKER" --list
