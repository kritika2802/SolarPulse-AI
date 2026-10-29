from __future__ import annotations

import logging
import os
import shutil
from collections.abc import Iterator
from typing import Any

import pytest

pyspark = pytest.importorskip("pyspark", reason="pyspark not installed (optional 'spark' extra)")
# Some sandboxes cannot resolve their own hostname; harmless elsewhere.
os.environ.setdefault("SPARK_LOCAL_IP", "127.0.0.1")
os.environ.setdefault("SPARK_LOCAL_HOSTNAME", "localhost")
# py4j logs at INFO from __del__ during interpreter shutdown, after pytest closed its streams.
logging.getLogger("py4j").setLevel(logging.WARNING)
if shutil.which("java") is None:
    pytest.skip("Java runtime not available for Spark", allow_module_level=True)


@pytest.fixture(scope="session")
def spark() -> Iterator[Any]:
    from pyspark.sql import SparkSession

    session = (
        SparkSession.builder.master("local[1]")
        .appName("solarpulse-tests")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.shuffle.partitions", "1")
        .config("spark.ui.enabled", "false")
        .getOrCreate()
    )
    yield session
    session.stop()
