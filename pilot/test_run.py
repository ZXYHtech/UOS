import json
from pathlib import Path
import tempfile
import unittest
import io
import usage
import policy
import report
from unittest.mock import patch
import run

HERE = Path(__file__).resolve().parent


class Pilot(unittest.TestCase):
    def setUp(self):
        self.goal = run.read(HERE / "goal.json")
        self.agents = run.read(HERE / "codex.json")
        self.state = run.initial(self.goal)
        self.avail = patch("adapters.available", return_value=True)
        self.avail.start()
        self.addCleanup(self.avail.stop)
        self.good = "采购单、料号、数量、隔离、通知采购"
        self.check = dict(ok=True, score=90, quote="采购单", why="已核对")
        self.result = dict(checks=[self.check, dict(self.check)], feedback="意见")

    def call(self, answer):
        with patch("adapters.invoke", return_value=answer):
            run.step(self.goal, self.state, self.agents, lambda: None)

    def test_auto(self):
        self.call("plan")
        self.call(self.good)
        self.call(json.dumps(self.result))
        self.call("extra")
        self.assertEqual((self.state["status"], self.state["calls"]), ("ACCEPTED", 3))

    def test_mid(self):
        self.agents["writer"]["tier"] = 3
        self.call("plan")
        self.assertEqual(self.state["phase"], "write")
        self.assertFalse(self.state["artifact"])

    def test_one_weak_score(self):
        self.call("plan")
        self.result["checks"][1]["score"] = 89
        self.call(self.good)
        self.call(json.dumps(self.result))
        self.assertEqual(self.state["phase"], "start")

    def test_no_self_approval(self):
        del self.agents["judge"]
        self.agents["writer"]["roles"].append("review")
        with self.assertRaises(ValueError):
            self.call("no")

    def test_reassign(self):
        self.call("plan")
        self.agents["writer2"] = dict(self.agents["writer"])
        self.call("采购单")
        self.call(json.dumps(self.result))
        self.call("plan2")
        self.call(self.good)
        self.assertEqual(self.state["author"], "writer2")

    def test_seed_rejected(self):
        self.goal["mode"] = "review"
        self.state = run.initial(self.goal, "采购单")
        self.call(json.dumps(self.result))
        self.assertEqual(self.state["status"], "NEEDS_DECISION")
        self.assertEqual(self.state["artifact"], "采购单")

    def test_review_missing_or_invalid(self):
        self.call("plan")
        self.call(self.good)
        self.call("PASS")
        self.call('{"checks":[]}')
        self.check["quote"] = "编造的引文"
        self.call(json.dumps(self.result))
        self.assertEqual(self.state["status"], "NEEDS_DECISION")
        self.assertEqual(self.state["reviews"], 0)

    def test_hard_length_limit(self):
        self.goal["max_chars"] = 5
        self.assertFalse(run.evaluate(self.goal, self.good, json.dumps(self.result))[0])

    def test_limits(self):
        self.goal["max_calls"] = 1
        self.call(self.good)
        self.assertEqual(self.state["status"], "LIMIT_REACHED")

    def test_time_and_drift(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            self.goal["start_at"] = "2099-01-01T00:00:00+08:00"
            run.write(p / "input", run.dump(self.goal))
            args = run.argparse.Namespace(run_dir=p / "job", goal=p / "input", once=True,
                                          roster=HERE / "codex.json", seed=None)
            self.assertEqual(run.run(args), 3)
            self.assertEqual(run.read(p / "job/state.json")["calls"], 0)
            self.goal["threshold"] = 10
            run.write(p / "input", run.dump(self.goal))
            with self.assertRaises(ValueError):
                run.run(args)

    def test_tool_and_context(self):
        for k, v in [("tools", ["web"]), ("context_class", "XL")]:
            with self.assertRaises(ValueError):
                run.choose(dict(self.goal, **{k: v}), self.state, self.agents)

    def test_permission_cycle(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "ledger.json"
            agent = self.agents["writer"]
            def apply(i, goal=None):
                return policy.apply(path, goal or self.goal, "writer", agent, str(i))
            for i, expected in enumerate(["guided", "guided", "trial", "direct",
                                          "guided", "guided", "trial", "direct"]):
                decision = apply(i)
                self.assertEqual(decision["route"], expected)
                if i == 2:
                    self.assertEqual(apply(100)["route"], "guided")
                policy.settle(path, decision, "hash", i != 3, 10 if i == 3 else 95, str(i))
                policy.settle(path, decision, "hash", False, 0, str(i))
            self.assertEqual(apply(9, dict(self.goal, risk="HIGH"))["route"], "guided")
            self.assertEqual(apply(10, dict(self.goal, family="other"))["route"], "guided")
            self.assertEqual(apply(11, dict(self.goal, rubric_version=2))["route"], "guided")

    def test_no_replay_promotion(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "ledger.json"
            for i in range(4):
                decision = policy.apply(path, self.goal, "writer", self.agents["writer"], str(i))
                self.assertEqual(decision["route"], "guided")
                policy.settle(path, decision, "hash", True, 100, "same-task")

    def test_exact_no_model(self):
        goal = dict(self.goal, mode="review", grader="exact", expected=self.good, criteria=["match"])
        for seed, result in [(self.good, "ACCEPTED"), ("错误", "NEEDS_DECISION")]:
            state = run.initial(goal, seed)
            with patch("adapters.invoke") as model:
                run.step(goal, state, {}, lambda: None)
                model.assert_not_called()
                self.assertEqual(state["status"], result)
                self.assertEqual(state["calls"], 0)

    def test_usage(self):
        raw = dict(input_tokens=50, output_tokens=10, cached_input_tokens=40)
        stream = io.BytesIO((json.dumps(dict(type="turn.completed", usage=raw)) + "\n").encode())
        self.assertEqual(usage.codex(stream)["total"], 60)
        self.assertEqual(usage.normalize(dict(prompt_tokens=50, completion_tokens=10,
                                              prompt_cache_hit_tokens=40)), usage.normalize(raw))
        self.goal["token_budget"] = 60
        def model(agent, prompt, timeout, event):
            event["usage"] = usage.normalize(raw)
            return "plan"
        with patch("adapters.invoke", side_effect=model):
            for _ in range(2):
                run.step(self.goal, self.state, self.agents, lambda: None)
        self.assertEqual(self.state["status"], "LIMIT_REACHED")
        self.assertEqual(self.state["calls"], 1)

    def test_missing_usage(self):
        self.goal["token_budget"] = 500
        self.call("plan")
        self.call("candidate")
        self.assertEqual(self.state["reason"], "TOKEN_USAGE_UNKNOWN")
        self.assertEqual(usage.summary(self.state)["unknown_calls"], 1)

    def test_total_includes_failed_runs(self):
        with tempfile.TemporaryDirectory() as d:
            paths = []
            for i in (1, 2):
                p = Path(d) / str(i)
                paths.append(p)
                p.mkdir()
                event = dict(phase="write", agent="worker", outcome="ok",
                             usage=dict(total=i*100), retry=i == 1)
                run.write(p / "state.json", run.dump(dict(uid=i, history=[event], roster="t",
                          status="ACCEPTED" if i == 2 else "LIMIT_REACHED")))
                run.write(p / "goal.json", run.dump(self.goal))
                if i == 2:
                    run.write(p / "accepted.txt", "verified")
            group, = report.compare(paths + paths).values()
            self.assertEqual(group["tokens_per_acceptance"], 300)
            self.assertEqual(group["steps"]["write/worker/default"]["retry_tokens"], 100)

    def test_real_routing_logic(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "ledger.json"
            self.goal.update(grader="exact", criteria=["内容一致"], expected=self.good)
            for n, route in enumerate(["guided", "guided", "trial", "guided"]):
                self.goal["goal"] = "goal" + str(n)
                state = run.initial(self.goal)
                with patch("adapters.invoke", return_value="错误" if n == 2 else self.good):
                    while state["reviews"] < 1:
                        run.step(self.goal, state, self.agents, lambda: None, path)
                self.assertEqual(state["permission"]["route"], route)
                self.assertEqual(state["calls"], 1 if n == 2 else 2)


if __name__ == "__main__":
    unittest.main()
