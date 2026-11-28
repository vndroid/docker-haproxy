# HAProxy for container

[HAProxy](https://www.haproxy.org/), The Reliable, High Performance TCP/HTTP Load Balancer.

## Latest version

| Branch | Release date | End of life | Latest version | Links |
| --- | --- | --- | --- | --- |
| [3.4](http://git.haproxy.org/?p=haproxy-3.4.git) | 2026-06-03 | 2031-Q2 (LTS) | 3.4.5 | [git](http://git.haproxy.org/git/haproxy-3.4.git/) |
| [3.2](http://git.haproxy.org/?p=haproxy-3.2.git) | 2025-05-28 | 2030-Q2 (LTS) | 3.2.24 | [git](http://git.haproxy.org/git/haproxy-3.2.git/) |
| [3.0](http://git.haproxy.org/?p=haproxy-3.0.git) | 2024-05-29 | 2029-Q2 (LTS) | 3.0.28 | [git](http://git.haproxy.org/git/haproxy-3.0.git/) |

## Automated tool

Checks the HAProxy remote repository for the latest stable tag and updates
`HAPROXY_VERSION`, `HAPROXY_URL`, and `HAPROXY_SHA256` in the corresponding
Dockerfile.

The tool retrieves tags with `git ls-remote --tags --refs` and only considers
stable releases from the selected branch. It obtains the SHA256 checksum from
the official HAProxy download site and validates the archive filename. Resource
downloads prefer the host's `curl` command and fall back to Python's standard
library when `curl` is unavailable.

```bash
# Check and update every detected branch (for example, 3.0, 3.2, and 3.4)
uv run tools update

# Check without modifying files; exits with status 1 when an update is available
uv run tools update --check

# Preview the version and SHA256 without modifying files
uv run tools update --dry-run

# Only check and update a specific branch
uv run tools update --branch 3.0

# Limit the update to multiple specific branches
uv run tools update --branch 3.0 --branch 3.2

# Update to a specific stable release (replace 3.0.31 with the desired version)
uv run tools update --version=3.0.31
uv run tools update --branch 3.0 --version=3.0.31
```

`--version` selects a single branch from the version's major and minor numbers.
If you also pass `--branch`, it must match the version. The requested version
must be newer than `HAPROXY_VERSION` in that branch's Dockerfile and have a
matching stable tag. An equal or older version exits with status 2 before any
network requests. You can combine `--version` with `--check` or `--dry-run`.

If the repository root cannot be detected automatically, specify it explicitly
with `--root /path/to/repository`.
