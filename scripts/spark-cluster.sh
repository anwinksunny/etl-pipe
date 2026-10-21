#!/usr/bin/env bash
#
# Start / stop a real Apache Spark standalone cluster (1 master + N workers).
#
# Each worker is an independent JVM that registers with the master, so the same
# script works for a single dev box (all processes on one host) or for the
# proposal's multi-laptop deployment. For multiple laptops:
#
#   Laptop 1 (master):
#     SPARK_MASTER_HOST=<laptop-1-tailscale-ip> scripts/spark-cluster.sh start master
#
#   Laptops 2..N (workers, one command per machine):
#     SPARK_MASTER_HOST=<laptop-1-tailscale-ip> \
#       SPARK_WORKER_HOST=<this-laptop-tailscale-ip> \
#       scripts/spark-cluster.sh start worker <n>
#
# SPARK_MASTER_HOST is the address workers use to reach the master.
# SPARK_WORKER_HOST is the address this machine advertises to the master (it
# must be reachable from the master and from the driver); when omitted the
# script auto-detects the Tailscale IPv4, falling back to the first host IP.
#
# Usage:
#   scripts/spark-cluster.sh start            # master + 3 workers on this host
#   scripts/spark-cluster.sh start master     # master only (multi-laptop setup)
#   scripts/spark-cluster.sh start worker 2   # just one worker on this host
#   scripts/spark-cluster.sh stop             # stop everything this host started
#   scripts/spark-cluster.sh status           # master UI summary
#
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-$ROOT/.venv/bin/python}"
if [[ ! -x "$PYTHON" ]]; then
  PYTHON="$(command -v python3)"
fi

SPARK_HOME="${SPARK_HOME:-$("$PYTHON" -c 'import os, pyspark; print(os.path.dirname(pyspark.__file__))')}"
export SPARK_HOME

# JAVA_HOME is required by Spark's daemon scripts.
if [[ -z "${JAVA_HOME:-}" ]]; then
  for candidate in /usr/lib/jvm/java-17-openjdk-amd64 /usr/lib/jvm/default-java; do
    if [[ -d "$candidate" ]]; then
      export JAVA_HOME="$candidate"
      break
    fi
  done
fi

detect_host() {
  local detected
  if command -v tailscale >/dev/null 2>&1; then
    detected="$(tailscale ip -4 2>/dev/null | head -n 1 || true)"
  fi
  if [[ -z "${detected:-}" ]] && command -v ip >/dev/null 2>&1; then
    detected="$(ip -4 addr show tailscale0 2>/dev/null | awk '/inet / {print $2}' | cut -d/ -f1 | head -n 1)"
  fi
  if [[ -z "${detected:-}" ]]; then
    detected="$(hostname -I 2>/dev/null | awk '{print $1}')"
  fi
  echo "${detected:-127.0.0.1}"
}

# The master laptop binds to its own reachable address; worker laptops use
# SPARK_MASTER_HOST to find it. On a single host both default to the local IP.
MASTER_HOST="${SPARK_MASTER_HOST:-${SPARK_CLUSTER_HOST:-$(detect_host)}}"
LOCAL_HOST="${SPARK_WORKER_HOST:-$(detect_host)}"
MASTER_PORT="${SPARK_MASTER_PORT:-7077}"
MASTER_WEBUI="${SPARK_MASTER_WEBUI_PORT:-8080}"
MASTER_URL="${SPARK_MASTER_URL:-spark://$MASTER_HOST:$MASTER_PORT}"
NUM_WORKERS="${SPARK_WORKERS:-3}"
WORKER_CORES="${SPARK_WORKER_CORES:-2}"
WORKER_MEMORY="${SPARK_WORKER_MEMORY:-900m}"

RUN_DIR="$ROOT/spark/run"
LOG_DIR="$ROOT/spark/logs"
WORK_DIR="$ROOT/spark/work"
mkdir -p "$RUN_DIR" "$LOG_DIR" "$WORK_DIR"

export PYSPARK_PYTHON="$PYTHON"
export PYSPARK_DRIVER_PYTHON="$PYTHON"

pid_file() { echo "$RUN_DIR/$1.pid"; }

is_running() {
  local pid="$1"
  [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null
}

start_master() {
  local pidfile; pidfile="$(pid_file master)"
  if is_running "$(cat "$pidfile" 2>/dev/null || true)"; then
    echo "master already running (pid $(cat "$pidfile"))"
    return 0
  fi
  echo "starting master on $MASTER_URL (ui http://$MASTER_HOST:$MASTER_WEBUI)"
  SPARK_LOCAL_IP="$MASTER_HOST" nohup "$SPARK_HOME/bin/spark-class" \
    org.apache.spark.deploy.master.Master \
    --host "$MASTER_HOST" --port "$MASTER_PORT" --webui-port "$MASTER_WEBUI" \
    >"$LOG_DIR/master.log" 2>&1 &
  echo $! >"$pidfile"
  sleep 3
}

start_worker() {
  local index="${1:?worker index required}"
  local webui=$((MASTER_WEBUI + index))
  local pidfile; pidfile="$(pid_file "worker-$index")"
  if is_running "$(cat "$pidfile" 2>/dev/null || true)"; then
    echo "worker $index already running (pid $(cat "$pidfile"))"
    return 0
  fi
  local workdir="$WORK_DIR/worker-$index"
  mkdir -p "$workdir"
  echo "starting worker $index at $LOCAL_HOST -> $MASTER_URL (ui :$webui, ${WORKER_CORES} cores, ${WORKER_MEMORY})"
  SPARK_LOCAL_IP="$LOCAL_HOST" nohup "$SPARK_HOME/bin/spark-class" \
    org.apache.spark.deploy.worker.Worker "$MASTER_URL" \
    --host "$LOCAL_HOST" --webui-port "$webui" \
    --cores "$WORKER_CORES" --memory "$WORKER_MEMORY" --work-dir "$workdir" \
    >"$LOG_DIR/worker-$index.log" 2>&1 &
  echo $! >"$pidfile"
  sleep 2
}

stop_all() {
  local stopped=0
  for pidfile in "$RUN_DIR"/*.pid; do
    [[ -e "$pidfile" ]] || continue
    local pid; pid="$(cat "$pidfile")"
    if is_running "$pid"; then
      kill "$pid" 2>/dev/null || true
      stopped=$((stopped + 1))
    fi
    rm -f "$pidfile"
  done
  # Workers fork executor JVMs; clean up any that outlive their worker.
  pkill -f "org.apache.spark.deploy.worker.Worker" 2>/dev/null || true
  pkill -f "org.apache.spark.deploy.master.Master" 2>/dev/null || true
  echo "stopped $stopped process(es)"
}

status_cluster() {
  "$PYTHON" - "$MASTER_HOST" "$MASTER_WEBUI" <<'PY'
import json
import sys
import urllib.request

host, port = sys.argv[1], sys.argv[2]
url = f"http://{host}:{port}/json/"
try:
    with urllib.request.urlopen(url, timeout=5) as response:
        data = json.load(response)
except Exception as exc:  # noqa: BLE001
    print(f"master UI unreachable at {url}: {exc}")
    sys.exit(1)

workers = data.get("workers", [])
print(f"master: {data.get('url', '?')}  state: {data.get('status', '?')}")
print(f"alive workers: {sum(1 for w in workers if w.get('state') == 'ALIVE')}/{len(workers)}")
print(f"cores: {data.get('cores')}  used cores: {data.get('coresused')}")
print(f"memory: {data.get('memory')} MiB  used: {data.get('memoryused')} MiB")
for index, worker in enumerate(sorted(workers, key=lambda w: w.get("id", "")), start=1):
    print(
        f"  worker {index}: {worker.get('host')}:{worker.get('port')} "
        f"state={worker.get('state')} cores={worker.get('cores')} "
        f"mem={worker.get('memory')}MiB used={worker.get('memoryused')}MiB"
    )
PY
}

case "${1:-status}" in
  start)
    case "${2:-all}" in
      master)
        start_master
        ;;
      worker)
        start_worker "${3:-1}"
        ;;
      all)
        start_master
        for i in $(seq 1 "$NUM_WORKERS"); do
          start_worker "$i"
        done
        ;;
      *)
        echo "usage: $0 start [master|worker <n>]" >&2
        exit 2
        ;;
    esac
    sleep 2
    status_cluster || true
    ;;
  master)
    start_master
    sleep 2
    status_cluster || true
    ;;
  worker)
    start_worker "${2:-1}"
    sleep 2
    status_cluster || true
    ;;
  stop)
    stop_all
    ;;
  status)
    status_cluster
    ;;
  *)
    echo "usage: $0 {start [worker <n>]|worker <n>|stop|status}" >&2
    exit 2
    ;;
esac
