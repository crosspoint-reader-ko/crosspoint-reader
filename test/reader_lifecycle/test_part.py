"""CTest selects the positive part. Standalone invocations keep the complete driver."""
import os


def positive_only():
    return os.environ.get("XP_READER_TEST_PART") == "positive"
