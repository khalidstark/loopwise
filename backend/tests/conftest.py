import os
import tempfile

# A throwaway database and no replay cache, set before the app is imported.
os.environ["LOOPWISE_DATA"] = tempfile.mkdtemp(prefix="loopwise-test-")
os.environ["LOOPWISE_CACHE"] = "0"
os.environ["LOOPWISE_DEMO"] = "builtin"
os.environ["LOOPWISE_TEACHER_KEY"] = "test-key"
