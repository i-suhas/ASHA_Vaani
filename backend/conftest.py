"""Root conftest for the backend pytest package. Loaded for every run started from /app/backend.

pytest.ini passes `-n 2 --dist loadscope` through addopts. Those flags belong to pytest-xdist, so when
xdist is turned off (`-p no:xdist`) or missing, pytest rejects them ("unrecognized arguments: -n --dist")
and no tests run. This shim registers no-op `-n` / `--dist` options in that case, so the same command
runs the tests serially instead. Do not edit; add fixtures in tests/conftest.py.
"""


def pytest_addoption(parser, pluginmanager):
    if pluginmanager.hasplugin("xdist"):
        return  # pytest-xdist owns -n / --dist
    group = parser.getgroup(
        "xdist-fallback", "pytest-xdist is disabled; -n/--dist are accepted and ignored (serial run)"
    )
    # _addoption (not addoption): pytest reserves lowercase short options for core use, and only the
    # private variant allows "-n". pytest-xdist registers "-n" the same way.
    group._addoption("-n", "--numprocesses", dest="numprocesses", default=None,
                     help="ignored: pytest-xdist is disabled")
    group._addoption("--dist", dest="dist", default="no",
                     help="ignored: pytest-xdist is disabled")
