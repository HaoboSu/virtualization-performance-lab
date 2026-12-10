#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 2 || $# -gt 3 ]]; then
    echo "Usage: $0 <load: 25|50|75|100> <run-number> [study-name]" >&2
    exit 2
fi

LOAD="$1"
RUN_NUMBER="$2"
STUDY_NAME="${3:-formal_v2}"
DURATION_SECONDS="${CONTENTION_DURATION_SECONDS:-65}"
CPU_WORKERS="${CPU_WORKERS:-2}"
CPU_METHOD="int64"
COLLECTION_PROTOCOL="${COLLECTION_PROTOCOL:-cpu_fixed_v2}"
EXPERIMENT_GROUP="${EXPERIMENT_GROUP:-unknown}"
ISOLATION_MODE="${ISOLATION_MODE:-unknown}"
PINNED_CPUS="${PINNED_CPUS:-unpinned}"
OUTPUT_ROOT="${OUTPUT_ROOT:-$HOME/vpl}"

if ! command -v stress-ng >/dev/null 2>&1; then
    echo "ERROR: stress-ng is not installed." >&2
    exit 1
fi

OUTPUT_DIR="$OUTPUT_ROOT/results/contention/$STUDY_NAME"
OUTPUT_FILE="$OUTPUT_DIR/contention_${LOAD}_run_${RUN_NUMBER}.txt"
TEMP_FILE="${OUTPUT_FILE}.tmp"
mkdir -p "$OUTPUT_DIR"

if [[ -e "$OUTPUT_FILE" || -e "$TEMP_FILE" ]]; then
    echo "ERROR: refusing to overwrite existing log: $OUTPUT_FILE" >&2
    exit 1
fi

CLOCK_SYNC="unknown"
if command -v timedatectl >/dev/null 2>&1; then
    CLOCK_SYNC="$(timedatectl show --property=NTPSynchronized --value 2>/dev/null || echo unknown)"
fi
if [[ "$CLOCK_SYNC" == "unknown" || -z "$CLOCK_SYNC" ]] && [[ -n "${HOST_CLOCK_SYNCHRONIZED:-}" ]]; then
    CLOCK_SYNC="$HOST_CLOCK_SYNCHRONIZED"
fi

{
    echo "study_name: $STUDY_NAME"
    echo "collection_protocol: $COLLECTION_PROTOCOL"
    echo "experiment_group: $EXPERIMENT_GROUP"
    echo "isolation_mode: $ISOLATION_MODE"
    echo "pinned_cpus: $PINNED_CPUS"
    echo "configured_load_percent: $LOAD"
    echo "run_number: $RUN_NUMBER"
    echo "contention_duration_seconds: $DURATION_SECONDS"
    echo "cpu_workers: $CPU_WORKERS"
    echo "cpu_method: $CPU_METHOD"
    echo "hostname: $(hostname)"
    echo "kernel: $(uname -sr)"
    echo "stress_ng_version: $(stress-ng --version)"
    echo "clock_synchronized: $CLOCK_SYNC"
    echo "started_at: $(date --iso-8601=ns)"
    echo
    stdbuf -oL stress-ng \
        --cpu "$CPU_WORKERS" \
        --cpu-load "$LOAD" \
        --cpu-method "$CPU_METHOD" \
        --timeout "${DURATION_SECONDS}s" \
        --temp-path /tmp \
        --metrics-brief
    echo
    echo "finished_at: $(date --iso-8601=ns)"
    echo "exit_status: 0"
} 2>&1 | tee "$TEMP_FILE"

mv "$TEMP_FILE" "$OUTPUT_FILE"
echo "Saved: $OUTPUT_FILE"
