"""Settings for the watch list and alert rule, and a Spark session that works
both on a laptop and on the NYU cluster.

The rule numbers here are the batch versions of RuleConfig in
streaming/alert_rule.py. When we settle on final numbers (after the backtest),
copy them into streaming/alert_rule.py too so the live demo matches.
"""
import os
import subprocess
import sys
from dataclasses import dataclass, field

# Which complaint types count as a "problem" once Tanisha's reviews_labeled exists.
# Defect and safety only, as in the proposal ("Only defect and safety complaints count as
# quality problems") and Tanisha's "quality problem" score in classify/03.
PROBLEM_TYPES = ("defect", "safety")


@dataclass(frozen=True)
class AlertConfig:
    window_days: int = 30        # rolling window for n_reviews / n_problem / problem_share
    min_reviews: int = 10        # reviews in the window before an alert can fire
    min_problems: int = 3        # problem reviews in the window before an alert can fire
    ratio: float = 2.0           # window share must be at least ratio x baseline
    min_history: int = 20        # older reviews (before the window) needed to use the product's own share
    dept_normal_days: int = 365  # department normal = problem share over this many days before today
    dept_min_reviews: int = 100  # fewer than this in that period -> use the department's share to date
    problem_types: tuple = field(default=PROBLEM_TYPES)


DEFAULT = AlertConfig()


def _java_major(java_home):
    """Major Java version of a JDK folder (from its `release` file), or None."""
    try:
        with open(os.path.join(java_home, "release")) as f:
            for line in f:
                if line.startswith("JAVA_VERSION="):
                    v = line.split("=", 1)[1].strip().strip('"')
                    return int(v.split(".")[1] if v.startswith("1.") else v.split(".")[0])
    except (OSError, ValueError, IndexError):
        pass
    return None


def _use_java_17_on_mac():
    """Spark 3.5 fails on Java 23+ ("getSubject is not supported"). On macOS,
    switch a local run to Java 17 when JAVA_HOME is missing or too new."""
    if sys.platform != "darwin":
        return
    current = os.environ.get("JAVA_HOME")
    major = _java_major(current) if current else None
    if major is not None and major <= 21:
        return
    try:
        jdk17 = subprocess.check_output(["/usr/libexec/java_home", "-v", "17"],
                                        text=True, stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        print(f"Warning: JAVA_HOME is Java {major}; Spark 3.5 needs Java 17 (or 11). Install a JDK 17.",
              file=sys.stderr)
        return
    os.environ["JAVA_HOME"] = jdk17
    print(f"Using Java 17 for Spark: {jdk17}", file=sys.stderr)


def get_spark(app_name="alerts", driver_memory="6g"):
    """SparkSession for local runs and spark-submit.

    Local runs (plain `python ...`): point the Python workers at this same
    interpreter, and use Java 17 on macOS if JAVA_HOME is missing or too new.
    Under spark-submit on the cluster nothing is changed.
    """
    from pyspark.sql import SparkSession

    local = "PYSPARK_GATEWAY_PORT" not in os.environ   # set when launched by spark-submit
    if local:
        os.environ.setdefault("PYSPARK_PYTHON", sys.executable)
        os.environ.setdefault("PYSPARK_DRIVER_PYTHON", sys.executable)
        _use_java_17_on_mac()

    builder = (SparkSession.builder.appName(app_name)
               .config("spark.sql.session.timeZone", "UTC"))
    if local:
        builder = (builder.master("local[*]")
                   .config("spark.driver.memory", driver_memory)
                   .config("spark.sql.shuffle.partitions", "16"))
    spark = builder.getOrCreate()
    spark.sparkContext.setLogLevel("ERROR")
    return spark
