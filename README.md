# Reference API Buddy

Reference API Buddy is a small caching proxy for public reference APIs such as ConceptNet, DBpedia and Wikidata, which runs inside a Python process or beside it from the command line. It is for people building NLP and LLM pipelines who call the same slow-changing reference data on every test run and want to stop paying for it in time, money and rate limits.

**Field guide: [tinkermonkey.github.io/reference-api-buddy](https://tinkermonkey.github.io/reference-api-buddy/)**, with the idea behind it, a worked example, the security trade-off, and where it stands.

[![PyPI](https://img.shields.io/pypi/v/reference-api-buddy)](https://pypi.org/project/reference-api-buddy/) [![CI](https://github.com/tinkermonkey/reference-api-buddy/actions/workflows/ci.yml/badge.svg)](https://github.com/tinkermonkey/reference-api-buddy/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

![Reference API Buddy: ask the reference API once, read the answer from disk after that](https://raw.githubusercontent.com/tinkermonkey/reference-api-buddy/main/documentation/field-guide/social-card.png)

## How it works

You set an API client's base URL to `http://127.0.0.1:<port>/<name>/` instead of the API's own. The proxy maps `<name>` to an upstream such as `https://api.conceptnet.io`, forwards the first request over HTTPS, keeps the response in SQLite, and answers repeats from the cache until their TTL runs out. Identical requests that arrive while the first is still in flight wait for its answer, and only cache misses count against the per-API rate limits you set.

It is a caching reverse proxy, the idea behind Squid, Varnish and nginx's `proxy_cache`, made small enough to embed: it uses only the Python standard library. It is not a general-purpose forward proxy or a man-in-the-middle proxy.

### The security trade-off

Your client talks to the proxy over plain HTTP on the local machine, and the proxy talks to the API over HTTPS with certificate verification on. That spares you from disabling certificate checks in your client or writing a custom client just to cache. The cost is that requests and responses, including any upstream API key you pass through, are unencrypted between your process and the proxy. It is meant for public, non-sensitive data: if the upstream API is sensitive, or you think something on the machine may be watching local traffic, don't use it.

An optional proxy key (`security.require_secure_key`) stops other software on the machine from using your proxy. It authorizes requests; it doesn't encrypt them.

## Install

```bash
pip install reference-api-buddy
```

Python 3.10 or later. No other packages are installed with it.

## Start

Embedded in your process:

```python
from reference_api_buddy import CachingProxy

proxy = CachingProxy({
    "server": {"host": "127.0.0.1", "port": 8080},
    "cache": {"database_path": "./api_cache.db"},  # omit for an in-memory cache
    "domain_mappings": {
        "conceptnet": {"upstream": "https://api.conceptnet.io", "ttl_seconds": 7200},
    },
})
proxy.start(blocking=False)
# ... point your client at http://127.0.0.1:8080/conceptnet ...
proxy.stop()
```

Or standalone, with the `api-buddy` command:

```bash
api-buddy --generate-config                 # writes api_buddy_config.json
api-buddy --config api_buddy_config.json    # starts the proxy; Ctrl+C stops it
```

The generated config turns the proxy key on, and `api-buddy` prints the key and the three ways to send it when it starts. Other options: `--host`, `--port`, `--log-level`, `--security-key-only`, `--version`.

## Example

The same ConceptNet lookup, sent twice:

```bash
curl "http://127.0.0.1:8080/conceptnet/c/en/example?limit=1"   # miss: forwarded to https://api.conceptnet.io/c/en/example?limit=1
curl "http://127.0.0.1:8080/conceptnet/c/en/example?limit=1"   # hit: answered from the cache
```

Afterwards the monitoring manager shows one entry, one hit and one miss, and one request that reached ConceptNet:

```python
monitor = proxy.get_monitoring_manager()
monitor.get_cache_stats()
# {'total_entries': 1, 'hit_count': 1, 'miss_count': 1, 'hit_rate': 0.5, 'sets': 1, ...}
monitor.get_upstream_stats()["overall"]["request_volumes"]
# {'total_requests_last_24h': 1, 'cache_hits_last_24h': 1, 'cache_hit_rate': 0.5, ...}
```

The field guide [walks through this request step by step](https://tinkermonkey.github.io/reference-api-buddy/#example).

## Configuration

Everything is optional except `domain_mappings`. The configuration is validated when the proxy is created, and an invalid one raises `ValueError` listing every problem. Values shown are the defaults unless marked as an example.

```python
config = {
    "server": {"host": "127.0.0.1", "port": 8080},      # port 0 picks a free port
    "domain_mappings": {                                 # example: one entry per API
        "conceptnet": {
            "upstream": "https://api.conceptnet.io",     # required
            "ttl_seconds": 7200,                         # optional, overrides cache.default_ttl_seconds
            "max_requests_per_second": 5,                # optional
            "max_requests_per_minute": 60,               # optional
        },
    },
    "cache": {
        "database_path": ":memory:",                     # or a file path, for a cache that survives restarts
        "default_ttl_seconds": 86400,                    # one day
        "max_cache_entries": 1000,                       # least recently used entries are evicted beyond this
        "max_cache_response_size": 10485760,             # larger responses are passed through, not cached
    },
    "throttling": {
        "default_requests_per_hour": 1000,               # hourly limit for each API
        "domain_limits": {"conceptnet": 500},            # example: hourly limit for one API
        "progressive_max_delay": 300,                    # longest wait, in seconds, before answering 429
    },
    "security": {
        "require_secure_key": False,
        "secure_key": None,                              # your own key; one is generated if you don't set it
        "log_security_events": True,
    },
    "admin": {"enabled": True, "rate_limit_per_minute": 10, "log_access": True},
    "logging": {
        "level": "INFO",
        "format": "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        "enable_console": True,
        "enable_file": False,
        "file_path": None,
        "max_file_size": 10485760,
        "backup_count": 5,
    },
}
```

What the settings do:

- **Caching.** GET and POST responses with a 2xx status are cached; errors and 429s never are. The cache key is the method and the URL with its query parameters sorted, plus the body for a POST. Headers are not part of the key, so responses fetched with different upstream credentials share an entry. Bodies over 1 KB are stored compressed. PUT and DELETE are forwarded without caching; PATCH is not supported yet.
- **Rate limits.** On a cache miss the proxy works out how long it would have to wait to stay inside every window (per second, per minute, per hour) and sleeps for the longest. If that wait is more than `progressive_max_delay`, it answers `429` with `Retry-After` and `X-RateLimit-*` headers instead. Cache hits never wait.
- **Proxy key.** With `require_secure_key` on, send the key as a path prefix (`/<key>/conceptnet/...`), as `?key=<key>`, as `X-API-Buddy-Key: <key>`, or as `Authorization: Bearer <key>`. Read it with `proxy.get_secure_key()`. It is removed before the request is cached or forwarded, so it never reaches the upstream API; the API's own credentials pass through unchanged.

## Monitoring

`proxy.get_monitoring_manager()` returns an object with `get_cache_stats()`, `get_upstream_stats()` (response times, error rates and volumes per API over the last 24 hours), `get_throttling_stats()`, `get_database_stats()` and `get_proxy_health()`.

The proxy also serves JSON admin endpoints, behind the proxy key when it is required and limited to `admin.rate_limit_per_minute` requests per client: `GET /admin/health`, `/admin/status`, `/admin/config` (with keys, secrets, passwords and tokens masked), `/admin/domains`, `/admin/cache`, `/admin/cache/<domain>`, and `POST /admin/validate-config`. Set `admin.enabled` to `false` to turn them off.

Known gaps are listed in the field guide's [where it stands](https://tinkermonkey.github.io/reference-api-buddy/#status).

## Documentation

- [Field guide](https://tinkermonkey.github.io/reference-api-buddy/): [the idea](https://tinkermonkey.github.io/reference-api-buddy/#idea), [worked example](https://tinkermonkey.github.io/reference-api-buddy/#example), [get started](https://tinkermonkey.github.io/reference-api-buddy/#start), [what ships](https://tinkermonkey.github.io/reference-api-buddy/#ships), [where it stands](https://tinkermonkey.github.io/reference-api-buddy/#status)
- [Changelog](CHANGELOG.md)
- [Design notes](documentation/): requirements, designs and plans for each feature, in numbered folders
- [Architecture model](documentation-robotics/): the project's [Documentation Robotics](https://github.com/tinkermonkey/documentation_robotics) model

## Development

```bash
git clone https://github.com/tinkermonkey/reference-api-buddy.git
cd reference-api-buddy
python -m venv .venv
source .venv/bin/activate
make install            # pip install -e ".[dev]"
make setup-dev          # installs the pre-commit hooks
make test               # pytest with coverage
make lint               # black, isort, flake8 and mypy
python -m build --wheel
```

`make test-performance` runs the performance tests, which call live external APIs. The pre-commit hooks format with Black and isort, lint with flake8 and type-check with mypy; `pre-commit run --all-files` runs them by hand.

### How it was built

This began as a side project, built from a pipeline-builder's need rather than deep networking expertise, so feedback from people who know HTTP and threading well is welcome. Most of the code was written with AI coding assistants (Claude through GitHub Copilot, with some GPT 4.1) from a requirements, design and plan written for each feature, kept in [documentation/](documentation/); [.github/copilot-instructions.md](.github/copilot-instructions.md) holds the guidelines they followed.

## Contributing

Report a bug or ask a question in [GitHub issues](https://github.com/tinkermonkey/reference-api-buddy/issues). To send a change, open a pull request with tests for what it changes, and run `make test` and the pre-commit hooks first. Please be respectful, patient and considerate.

## License

MIT. See [LICENSE](LICENSE).
