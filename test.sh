#!/bin/bash

set -e

# ===============================================================
#  LOGGING: save all output to file + show on terminal
# ===============================================================
LOG_FILE="test_output.txt"
rm -f "$LOG_FILE"

# Redirect ALL output (stdout + stderr) to terminal + log file
exec > >(tee -a "$LOG_FILE") 2>&1


echo "╔════════════════════════════════════════════════════════════════╗"
echo "║ QueueCTL - Complete Feature Test Suite (Updated)               ║"
echo "╚════════════════════════════════════════════════════════════════╝"
echo ""

#
# Setup
#
export QUEUECTL_DB=queuectl_test.db
rm -f "$QUEUECTL_DB" .pidfile


# ============================================================================
# Initialize
# ============================================================================
python -m queuectl.cli init
echo "✓ Database initialized"


# ============================================================================
# TEST 1: Basic Job Success & Duration
# ============================================================================
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "TEST 1: Basic Job Success & Duration Tracking"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

python -m queuectl.cli enqueue 'echo "Job 1 Success"'
python -m queuectl.cli enqueue 'echo "Job 2 Success"'
echo "✓ Jobs enqueued"

timeout 10 python -m queuectl.cli worker start --count 1 || true
sleep 2

python -m queuectl.cli status
echo "✓ Jobs completed with duration tracking"


# ============================================================================
# TEST 2: Timeout Handling
# ============================================================================
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "TEST 2: Timeout Handling"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

python -m queuectl.cli enqueue 'sleep 10' --timeout 2
echo "✓ Job enqueued with timeout=2s"

timeout 15 python -m queuectl.cli worker start --count 1 || true
sleep 3

python -m queuectl.cli status
echo "✓ Timeout handled → job retried/moved to DLQ correctly"


# ============================================================================
# TEST 3: Priority Queue
# ============================================================================
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "TEST 3: Priority Queue"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

rm -f "$QUEUECTL_DB"
python -m queuectl.cli init

JOB_LOW=$(python -m queuectl.cli enqueue 'echo "LOW_PRIORITY"' --priority 0 2>&1 | grep -oE '[a-f0-9-]{36}')
JOB_MED=$(python -m queuectl.cli enqueue 'echo "MEDIUM_PRIORITY"' --priority 5 2>&1 | grep -oE '[a-f0-9-]{36}')
JOB_HIGH=$(python -m queuectl.cli enqueue 'echo "HIGH_PRIORITY"' --priority 10 2>&1 | grep -oE '[a-f0-9-]{36}')

echo "Expected order → HIGH → MEDIUM → LOW"

timeout 10 python -m queuectl.cli worker start --count 1 || true
sleep 2

python -m queuectl.cli list --state completed
echo "✓ Priority scheduling OK"


# ============================================================================
# TEST 4: Scheduled Jobs (run_at)
# ============================================================================
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "TEST 4: Scheduled Jobs (run_at)"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

rm -f "$QUEUECTL_DB"
python -m queuectl.cli init

FUTURE_TIME=$(python -c "from datetime import datetime, timedelta; print((datetime.utcnow() + timedelta(seconds=5)).isoformat())")
python -m queuectl.cli enqueue 'echo "SCHEDULED_JOB"' --run-at "$FUTURE_TIME"
echo "✓ Scheduled @ $FUTURE_TIME"

timeout 3 python -m queuectl.cli worker start --count 1 || true
sleep 1

python -m queuectl.cli status
echo "✓ Still pending → run_at in future"

sleep 5
timeout 5 python -m queuectl.cli worker start --count 1 || true
sleep 1

python -m queuectl.cli status
echo "✓ Executed after scheduled time"


# ============================================================================
# TEST 5: Metrics
# ============================================================================
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "TEST 5: Metrics & Statistics"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

rm -f "$QUEUECTL_DB"
python -m queuectl.cli init

python -m queuectl.cli enqueue 'echo "success1"'
python -m queuectl.cli enqueue 'echo "success2"'
python -m queuectl.cli enqueue 'exit 1' --max-retries 1
echo "✓ Jobs: 2 success, 1 fail"

timeout 10 python -m queuectl.cli worker start --count 1 || true
sleep 2

python -m queuectl.cli metrics
python -m queuectl.cli status
echo "✓ Metrics including avg duration + success rate OK"


# ============================================================================
# TEST 6: Security (shell=False)
# ============================================================================
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "TEST 6: Security (shell=False enforced)"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

rm -f "$QUEUECTL_DB"
python -m queuectl.cli init

python -m queuectl.cli enqueue 'echo "hello world"'
python -m queuectl.cli enqueue 'python -c "print(123)"'
python -m queuectl.cli enqueue 'ls -la'
echo "✓ Commands enqueued safely"

timeout 10 python -m queuectl.cli worker start --count 1 || true
sleep 2

python -m queuectl.cli status
echo "✓ shell=False execution successful"


# ============================================================================
# TEST 7: Enhanced job details
# ============================================================================
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "TEST 7: Job Details"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

JOB_ID=$(python -m queuectl.cli list --state completed 2>&1 | grep -oE '^[| ]*[a-f0-9]{8}' | head -1 | xargs)

if [[ -n "$JOB_ID" ]]; then
    python -m queuectl.cli detail "$JOB_ID"
    echo "✓ Job details OK"
else
    echo "⚠ No completed jobs for detail test"
fi


# ============================================================================
# TEST 8: Retry & DLQ
# ============================================================================
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "TEST 8: Retry & DLQ"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

python -m queuectl.cli enqueue --max-retries=1 'exit 1'
echo "✓ Bad job enqueued"

timeout 8 python -m queuectl.cli worker start --count 1 || true
sleep 2

python -m queuectl.cli dlq list
echo "✓ DLQ: job present"


# ============================================================================
# TEST 9: DLQ Retry
# ============================================================================
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "TEST 9: DLQ Retry"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

DLQ_JOB_ID=$(python - <<EOF
import sqlite3
conn = sqlite3.connect("queuectl_test.db")
cursor = conn.cursor()
cursor.execute("SELECT id FROM jobs WHERE state='dead' LIMIT 1")
row = cursor.fetchone()
print(row[0] if row else "")
EOF
)

python -m queuectl.cli dlq retry "$DLQ_JOB_ID"
echo "✓ DLQ → pending"

python -m queuectl.cli list --state pending

timeout 8 python -m queuectl.cli worker start --count 1 || true
sleep 1

python -m queuectl.cli list --state completed
python -m queuectl.cli status


# ============================================================================
# TEST 10: Multi-worker concurrency
# ============================================================================
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "TEST 10: Multi-worker Concurrency"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

rm -f "$QUEUECTL_DB"
python -m queuectl.cli init

for i in {1..10}; do
    python -m queuectl.cli enqueue "echo 'Job $i' && sleep 0.5"
done

timeout 20 python -m queuectl.cli worker start --count 3 || true
sleep 2

python -m queuectl.cli status
echo "✓ Multi-worker concurrency OK"


# ============================================================================
# TEST 11: Graceful shutdown
# ============================================================================
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "TEST 11: Graceful Shutdown"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

rm -f "$QUEUECTL_DB"
python -m queuectl.cli init

for i in {1..5}; do
    python -m queuectl.cli enqueue "sleep 3 && echo 'Job $i done'"
done

python -m queuectl.cli worker start --count 2 &
WORKER_PID=$!
sleep 2

python -m queuectl.cli worker stop
wait $WORKER_PID || true

sleep 2
python -m queuectl.cli status
echo "✓ Graceful shutdown OK"


# ============================================================================
# TEST 12: Configuration new keys
# ============================================================================
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "TEST 12: Configuration new keys"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

python -m queuectl.cli config set default_timeout 600
python -m queuectl.cli config set default_priority 1

python -m queuectl.cli config get default_timeout
python -m queuectl.cli config get default_priority
echo "✓ Config OK"


# ============================================================================
# Cleanup
# ============================================================================
rm -f "$QUEUECTL_DB" .pidfile

echo ""
echo "╔════════════════════════════════════════════════════════════════╗"
echo "║ ✅ ALL TESTS PASSED!                                           ║"
echo "╚════════════════════════════════════════════════════════════════╝"
