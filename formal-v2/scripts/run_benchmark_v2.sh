#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 2 || $# -gt 3 ]]; then
    echo "Usage: $0 <load: 0|25|50|75|100> <run-number> [study-name]" >&2
    exit 2
fi

LOAD="$1"
RUN_NUMBER="$2"
STUDY_NAME="${3:-formal_v2}"
DURATION_SECONDS="${DURATION_SECONDS:-30}"
THREADS="${SYSBENCH_THREADS:-1}"
WARMUP_SECONDS="${WARMUP_SECONDS:-5}"
COLLECTION_PROTOCOL="${COLLECTION_PROTOCOL:-cpu_fixed_v2}"
EXPERIMENT_GROUP="${EXPERIMENT_GROUP:-unknown}"
ISOLATION_MODE="${ISOLATION_MODE:-unknown}"
PINNED_CPUS="${PINNED_CPUS:-unpinned}"
OUTPUT_ROOT="${OUTPUT_ROOT:-$HOME/vpl}"

if ! command -v sysbench >/dev/null 2>&1; then
    echo "ERROR: sysbench is not installed." >&2
    exit 1
fi

OUTPUT_DIR="$OUTPUT_ROOT/results/raw/$STUDY_NAME"
if [[ "$LOAD" == "0" ]]; then
    CONDITION="baseline"
else
    CONDITION="contention_${LOAD}"
fi

OUTPUT_FILE="$OUTPUT_DIR/${CONDITION}_run_${RUN_NUMBER}.txt"
TEMP_FILE="${OUTPUT_FILE}.tmp"
mkdir -p "$OUTPUT_DIR"

if [[ -e "$OUTPUT_FILE" || -e "$TEMP_FILE" ]]; then
    echo "ERROR: refusing to overwrite existing result: $OUTPUT_FILE" >&2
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
    echo "configured_neighbor_load_percent: $LOAD"
    echo "run_number: $RUN_NUMBER"
    echo "benchmark_duration_seconds: $DURATION_SECONDS"
    echo "benchmark_threads: $THREADS"
    echo "warmup_seconds: $WARMUP_SECONDS"
    echo "hostname: $(hostname)"
    echo "kernel: $(uname -sr)"
    echo "sysbench_version: $(sysbench --version)"
    echo "clock_synchronized: $CLOCK_SYNC"
    echo "warmup_started_at: $(date --iso-8601=ns)"
    if (( WARMUP_SECONDS > 0 )); then
        sysbench cpu --threads="$THREADS" --time="$WARMUP_SECONDS" run >/dev/null
    fi
    echo "warmup_finished_at: $(date --iso-8601=ns)"
    read -r _ u1 n1 s1 i1 w1 q1 sq1 st1 _ < /proc/stat
    echo "started_at: $(date --iso-8601=ns)"
    echo
    sysbench cpu --threads="$THREADS" --time="$DURATION_SECONDS" run
    echo
    read -r _ u2 n2 s2 i2 w2 q2 sq2 st2 _ < /proc/stat
    _dtot=$(( (u2-u1)+(n2-n1)+(s2-s1)+(i2-i1)+(w2-w1)+(q2-q1)+(sq2-sq1)+(st2-st1) ))
    _dstl=$(( st2 - st1 ))
    if (( _dtot > 0 )); then _sx100=$(( _dstl * 10000 / _dtot )); else _sx100=0; fi
    _s_int=$(( _sx100 / 100 ))
    _s_dec=$(( _sx100 % 100 ))
    echo "finished_at: $(date --iso-8601=ns)"
    printf "guest_steal_percent: %d.%02d\n" "$_s_int" "$_s_dec"
    echo "exit_status: 0"
} 2>&1 | tee "$TEMP_FILE"

mv "$TEMP_FILE" "$OUTPUT_FILE"
echo "Saved: $OUTPUT_FILE"
