#!/bin/bash
set -e

echo "Blue/Green Deployment Test Suite"
echo "==============================="

# Helper functions
check_service() {
    local service=$1
    echo "Checking $service..."
    if docker compose ps $service | grep -q "Up"; then
        echo "✅ $service is running"
        return 0
    else
        echo "❌ $service is not running"
        return 1
    fi
}

wait_for_health() {
    local service=$1
    local max_attempts=30
    local attempt=1
    
    echo "Waiting for $service to be healthy..."
    while [ $attempt -le $max_attempts ]; do
        if docker compose ps $service | grep -q "healthy"; then
            echo "✅ $service is healthy"
            return 0
        fi
        echo "Attempt $attempt/$max_attempts: $service not healthy yet..."
        sleep 2
        attempt=$((attempt + 1))
    done
    echo "❌ $service failed to become healthy"
    return 1
}

# 1. Baseline Test
echo "\n1. Testing Baseline Deployment"
echo "-----------------------------"
export ACTIVE_POOL=blue
docker compose up -d

# Wait for services to be ready
for service in app_blue app_green nginx alert_watcher; do
    check_service $service
done

# Wait for health checks
wait_for_health app_blue
wait_for_health app_green

# Test basic connectivity
echo "\nTesting connectivity..."
curl -s -f http://localhost:8080/healthz || (echo "❌ Health check failed" && exit 1)
echo "✅ Basic connectivity test passed"

# 2. Failover Test
echo "\n2. Testing Failover Detection"
echo "---------------------------"
echo "Current active pool: $ACTIVE_POOL"
echo "Stopping $ACTIVE_POOL container to trigger failover..."
docker compose stop "app_$ACTIVE_POOL"
echo "Waiting 30 seconds for failover to occur..."
sleep 30

# 3. Error Rate Test
echo "\n3. Testing Error Rate Detection"
echo "-----------------------------"
echo "Generating 5xx errors..."
for i in {1..20}; do
    curl -s -o /dev/null http://localhost:8080/non-existent &
done
echo "Waiting 30 seconds for error rate alert..."
sleep 30

# 4. Maintenance Mode Test
echo "\n4. Testing Maintenance Mode"
echo "-------------------------"
echo "Enabling maintenance mode..."
export MAINTENANCE_MODE=1
docker compose up -d alert_watcher

echo "Triggering test events in maintenance mode..."
docker compose stop app_blue
sleep 10

echo "Disabling maintenance mode..."
export MAINTENANCE_MODE=0
docker compose up -d alert_watcher

# Cleanup
echo "\nTest suite complete!"
echo "Check your Slack channel for the following alerts:"
echo "1. Failover alert from blue to green"
echo "2. High error rate alert"
echo "3. No alerts during maintenance mode"

echo "\nTo clean up the test environment:"
echo "docker compose down"