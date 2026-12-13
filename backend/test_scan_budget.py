import asyncio
import time
import unittest
from unittest import mock

from backend import scan


class AgentBudgetTest(unittest.TestCase):
    def test_slow_agent_still_yields_a_result_and_holds_its_port(self):
        def slow_agent(task, port=None):
            time.sleep(0.6)
            return {"camera_visible": True, "confidence": 0.9}

        premise = {"id": "p1", "name": "Shop", "lat": 1.0, "lng": 2.0, "address": {"full": "1 Main St"}}
        pano = {"url": "https://www.google.com/maps/@1,2,3a,75y,90h", "heading": 90.0}

        async def run():
            with mock.patch.object(scan, "AGENT_BUDGET_S", 0.1), \
                 mock.patch.object(scan, "_run_autocua", slow_agent), \
                 mock.patch.object(scan, "_screenshot", mock.AsyncMock(return_value=False)), \
                 mock.patch.object(scan, "save_agent_frame", return_value=False):
                t = time.monotonic()
                result = await scan.scan_one(premise, pano, port=9399)
                took = time.monotonic() - t
                late = scan.RUNNING_AGENTS.pop(9399)
                await late
                return result, took

        result, took = asyncio.run(run())
        self.assertLess(took, 0.5)  # did not wait for the agent
        self.assertEqual(result["type"], "result")
        self.assertFalse(result["camera_visible"])  # the timed-out agent's verdict is not trusted


if __name__ == "__main__":
    unittest.main()
