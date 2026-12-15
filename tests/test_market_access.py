import os
import unittest
from unittest.mock import patch

from scripts.market_access import require_market_access


class MarketAccessTests(unittest.TestCase):
    def test_local_collector_needs_proxy(self):
        with patch.dict(os.environ, {"IWENCAI_API_KEY": "dummy"}, clear=True):
            with self.assertRaises(RuntimeError):
                require_market_access()
            os.environ["HTTPS_PROXY"] = "http://localhost"
            require_market_access()

    def test_only_protected_cloud_context_can_use_runner_network(self):
        cloud = {"GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY": "zihengniu9/etf-rotation-desk-collector",
                 "GITHUB_REF": "refs/heads/main", "GITHUB_EVENT_NAME": "schedule",
                 "RUNNER_ENVIRONMENT": "github-hosted", "IWENCAI_API_KEY": "dummy"}
        with patch.dict(os.environ, cloud, clear=True):
            require_market_access()
            for key in cloud:
                with self.subTest(key=key), patch.dict(os.environ, {key: ""}), self.assertRaises(RuntimeError):
                    require_market_access()
