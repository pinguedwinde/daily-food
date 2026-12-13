import os
import tempfile

os.environ["DAILY_FOOD_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ["SECRET_KEY"] = "test-secret-key-test-secret-key-0123456789"
os.environ["APP_PASSWORD"] = "maison"
os.environ["ADMIN_PASSWORD"] = "chef"
os.environ.pop("DAILY_FOOD_DEV", None)
