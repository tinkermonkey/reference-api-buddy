# Performance Test Suite Documentation

## Overview

The performance test suite checks that the Reference API Buddy proxy stays responsive under sequential, concurrent and sustained load. The tests are in `test_proxy_performance.py`, in three classes. They call jsonplaceholder.typicode.com live, so they carry the `network` marker and are deselected by default.

## Test Categories

### 1. TestBasicPerformance
Sequential requests and cache behavior.

**Tests:**
- `test_sequential_requests_performance`: five endpoints requested twice, comparing cache misses with cache hits
- `test_repeated_requests_performance`: 50 requests to the same endpoint

**Key Assertions:**
- Cache hits are faster on average than misses, and the slowest hit is faster than the fastest miss
- Cache hit average response time < 25ms
- Cache miss average response time < 5 seconds
- Repeated requests: average < 25ms, 95th percentile < 50ms, slowest < 1 second

### 2. TestConcurrentPerformance
Concurrent request handling.

**Tests:**
- `test_concurrent_requests_same_endpoint`: 50 requests to the same endpoint from 10 workers (skipped when `CI=true`)
- `test_concurrent_requests_different_endpoints`: 30 different endpoints from 15 workers

**Key Assertions:**
- Every request succeeds
- Same endpoint: throughput > 20 requests/second, average < 500ms, 95th percentile < 1 second
- Different endpoints: throughput > 5 requests/second, average < 2 seconds

### 3. TestLoadPerformance
Higher-volume load.

**Tests:**
- `test_high_volume_sequential_load`: 100 sequential requests
- `test_sustained_concurrent_load`: 20 workers × 10 requests each (200 total) over 10 endpoints

**Key Assertions:**
- Sequential: error rate < 5%, average < 200ms
- Sustained: success rate > 90%, throughput > 15 requests/second, average < 1 second, 95th percentile < 2 seconds

## Performance Metrics

The test suite analyzes the following metrics for each test:

- **Response Times:** min, max, mean, median, 95th percentile, 99th percentile
- **Throughput:** requests per second
- **Success Rate:** percentage of successful requests
- **Error Rate:** percentage of failed requests

## Configuration

Tests use a separate configuration to avoid interference:

- **Port:** 18081 (different from smoke tests)
- **Cache Database:** Temporary file per test
- **Logging:** Reduced verbosity for performance
- **Endpoints:** jsonplaceholder.typicode.com (an httpbin.org mapping is configured but not requested)

## Running the Tests

```bash
# Run all performance tests (they are deselected unless the network marker is selected)
make test-performance
# or
pytest tests/performance_tests/ -m network -v

# Run one test class
pytest tests/performance_tests/test_proxy_performance.py::TestBasicPerformance -m network -v

# Run with timing output
pytest tests/performance_tests/ -m network -v --durations=10
```

## Performance Baselines

The thresholds the tests assert, gathered by kind of request:

| Metric | Cache Hit | Cache Miss | Concurrent (same endpoint) | Sustained Load |
|--------|-----------|------------|----------------------------|----------------|
| Average Response Time | < 25ms | < 5s | < 500ms | < 1s |
| 95th Percentile | < 50ms | N/A | < 1s | < 2s |
| Throughput | N/A | N/A | > 20 req/s | > 15 req/s |
| Failures allowed | none | none | none | < 10% |

## Test Architecture

The test suite uses a base class `PerformanceTestSuite` that provides:

1. **Proxy Setup/Teardown**: Automatic proxy lifecycle management
2. **Request Helper**: Standardized request method with timing
3. **Statistics Analysis**: Response time analysis utilities
4. **Cleanup**: Automatic database cleanup after tests

Each test class inherits from this base and focuses on specific performance aspects while maintaining consistent measurement methodology.

## Future Enhancements

Potential additions to the performance test suite:

1. **Memory Usage Tests**: Monitor memory consumption under load
2. **Long-running Tests**: Extended duration tests for stability
3. **Regression Testing**: Compare performance against baseline metrics
4. **Stress Testing**: Push system to failure points
5. **Different Payload Sizes**: Test performance with varying response sizes
