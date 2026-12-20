PY ?= python3

.PHONY: test test-python test-lua e2e install-env run clean

test: test-python test-lua

test-python:
	$(PY) -m unittest discover -s tests -p 'test_*.py' -v

test-lua:
	lua tests/test_bridge.lua
	luajit tests/test_bridge.lua

e2e:
	$(PY) scripts/e2e_demo.py

install-env:
	$(PY) tools/install_env_mod.py --all

run:
	PYTHONPATH=src $(PY) -m stormworks_mcp

clean:
	rm -rf src/*.egg-info build dist .pytest_cache
	find . -name __pycache__ -type d -exec rm -rf {} + 2>/dev/null || true