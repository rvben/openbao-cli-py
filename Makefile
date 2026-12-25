.EXPORT_ALL_VARIABLES:

SHELL = /bin/bash

# Upstream OpenBao version. Override: OPENBAO_VERSION=2.6.1 make wheels
OPENBAO_VERSION ?= $(shell grep '^__openbao_version__' openbao_cli/version.py | cut -d'"' -f2)

# PyPI package version, may carry a .postN suffix.
PACKAGE_VERSION ?= $(shell grep '^__version__' openbao_cli/version.py | cut -d'"' -f2)

PLATFORMS = darwin-arm64 darwin-x86_64 linux-x86_64 linux-arm64 windows-x86_64 windows-arm64

version:
	@echo "Package version:  $(PACKAGE_VERSION)"
	@echo "OpenBao version:  $(OPENBAO_VERSION)"

# Compare the version published to PyPI against the latest stable upstream
# release and report whether one is still owed. Set GITHUB_TOKEN to lift the
# anonymous GitHub API rate limit.
check-release:
	@python3 check_release.py

# Work out which version a release run is building. Reads the version input a
# dispatch or a workflow_call supplies, otherwise the tag in GITHUB_REF.
# Usage: INPUT_VERSION=2.6.3 make resolve-version
resolve-version:
	@python3 resolve_version.py

update-version:
	@python3 update_version.py $(PACKAGE_VERSION)

clean:
	rm -rf dist build openbao_cli.egg-info openbao_cli/bin

# Vendor one platform's binary.
# Usage: make download-binary TARGET_SYSTEM=darwin TARGET_MACHINE=arm64
download-binary:
	rm -rf openbao_cli/bin
	OPENBAO_VERSION=$(OPENBAO_VERSION) python3 download_binaries.py

# Build one platform wheel.
wheel:
	rm -rf build openbao_cli.egg-info
	TARGET_SYSTEM=$(TARGET_SYSTEM) TARGET_MACHINE=$(TARGET_MACHINE) uv build --wheel
	rm -rf openbao_cli/bin
	@ls -lh dist/*.whl | tail -1

wheels: clean update-version
	@for platform in $(PLATFORMS); do \
		system=$${platform%%-*}; \
		machine=$${platform#*-}; \
		echo ""; \
		echo "=== $$system-$$machine ==="; \
		TARGET_SYSTEM=$$system TARGET_MACHINE=$$machine $(MAKE) download-binary wheel || exit 1; \
	done
	@echo ""
	@echo "=== All wheels ==="
	@ls -lh dist/*.whl

sdist:
	uv build --sdist

fmt:
	uv run ruff format .
	uv run ruff check --fix .

# Install the exact uv the CI jobs run make lint and make test with.
ci-tools:
	pip install uv==0.14.0

lint:
	uv run ruff check .
	uv run ruff format --check .

test:
	uv run pytest tests/ -v

# upd resolves each action SHA pin through the GitHub API, which allows 60
# requests an hour per IP anonymously and then refuses the rest, failing the run
# with one error per pin. A token raises that to 5000. gh's token covers a local
# run, GITHUB_TOKEN a pipeline one, and an empty value degrades to anonymous.
UPD_TOKEN = GITHUB_TOKEN=$${GITHUB_TOKEN:-$$(gh auth token 2>/dev/null)}

# Routine dependency drift, applied in place. Capped at minor because a major
# is a breaking change that needs its release notes read first. The release
# cooldown lives in .updrc.toml rather than in a flag here: --min-age overrides
# the config, so a flag would silently win once the two disagreed.
update-deps:
	@$(UPD_TOKEN) upd --apply --max-bump minor --lang python,actions

# Majors are precisely what update-deps will never report: it exits 0 saying
# nothing is outdated while counting them as capped. That silence is how a
# deprecated action runtime goes unnoticed until it breaks a release. This
# reports everything and exits 1 when anything is behind.
check-deps:
	@$(UPD_TOKEN) upd --dry-run --lang python,actions

# Last gate before an irreversible PyPI upload: dist/ must hold exactly the
# six expected wheels for PACKAGE_VERSION, nothing missing and nothing extra.
check-dist:
	python3 check_dist.py $(PACKAGE_VERSION)

publish-test: check-dist
	uv run --with twine --no-project -- twine upload --repository testpypi dist/*

publish-prod: check-dist
	uv run --with twine --no-project -- twine upload --repository pypi dist/*

# Install the built wheel into a throwaway venv and check bao runs.
verify:
	@rm -rf /tmp/bao-verify
	@uv venv -q /tmp/bao-verify
	@uv pip install --python /tmp/bao-verify/bin/python --no-index --find-links dist "openbao-cli==$(PACKAGE_VERSION)"
	@/tmp/bao-verify/bin/bao version
	@rm -rf /tmp/bao-verify

# Exercise the binary for real: a --version check does not prove bao works.
verify-e2e:
	pip install dist/openbao_cli-*-manylinux_2_17_x86_64*.whl
	bao version
	bao server -dev -dev-root-token-id=root -dev-listen-address=127.0.0.1:8200 > /tmp/bao-dev.log 2>&1 & echo $$! > /tmp/bao-dev.pid
	@for i in $$(seq 1 30); do \
		if BAO_ADDR=http://127.0.0.1:8200 bao status > /dev/null 2>&1; then break; fi; \
		sleep 1; \
	done
	BAO_ADDR=http://127.0.0.1:8200 BAO_TOKEN=root bao status
	BAO_ADDR=http://127.0.0.1:8200 BAO_TOKEN=root bao secrets enable -path=smoke kv-v2
	BAO_ADDR=http://127.0.0.1:8200 BAO_TOKEN=root bao kv put smoke/canary value=verified
	BAO_ADDR=http://127.0.0.1:8200 BAO_TOKEN=root bao kv get -field=value smoke/canary | grep -qx verified
	@kill $$(cat /tmp/bao-dev.pid) && rm -f /tmp/bao-dev.pid
	@echo "End-to-end verification passed."

.PHONY: ci-tools version check-release resolve-version update-version clean download-binary wheel wheels sdist fmt lint test update-deps check-deps check-dist publish-test publish-prod verify verify-e2e

.PHONY: prepare-dependency-ci
prepare-dependency-ci:
	pipx install --force uv==0.12.5
