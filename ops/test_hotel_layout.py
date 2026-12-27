import json
import os
import subprocess
import unittest

from hotel_layout import BINDS, DATA, FLOW, SERVICES, STATE, render


class LayoutTest(unittest.TestCase):
    def setUp(self):
        self.base = dict(services={}, networks={"hotel": {"external": True}})
        self.live = {}
        for name in SERVICES:
            image = "sha256:" + "a" * 64
            self.base["services"][name] = dict(
                container_name=name,
                image=image,
                labels={},
                networks={"hotel": {}},
                depends_on={"postgres": {"condition": "service_healthy"}},
            )
            self.live[name] = dict(
                Name="/" + name,
                Config={"Cmd": ["uvicorn"]},
                Image=image,
                NetworkSettings={"Networks": {"hotel": {}}},
                Mounts=[],
            )
        self.base["services"]["api"]["environment"] = {"DATABASE": "never-persist"}
        self.mounts = self.live["api"]["Mounts"]
        for target, path in {**BINDS, "/app/app": "/incoming/app"}.items():
            self.mounts.append(
                dict(Type="bind", Destination=target, Source=str(path), RW=False)
            )
        self.mounts.append(
            dict(Type="volume", Name=DATA, Destination="/app/data", RW=True)
        )

    def model(self):
        return render(
            self.base, self.live, "v.2026.12.27.22.23.beta", "a" * 40, "b" * 64
        )

    def test_isolated_compose(self):
        model = self.model()
        raw = json.dumps(model)
        for forbidden in ("never-persist", "/incoming/", "postgres"):
            self.assertNotIn(forbidden, raw)
        api = model["services"]["api"]
        volumes = {v["target"]: v for v in api["volumes"]}
        self.assertIn("/releases/", volumes["/app/app"]["source"])
        self.assertEqual(volumes["/run/hotel-workers"]["source"], str(STATE))
        self.assertEqual(volumes["/run/flow-client.sha256"]["source"], str(FLOW))
        self.assertEqual(volumes["/app/data"]["source"], DATA)
        for v in volumes.values():
            if v["type"] == "bind":
                self.assertTrue(v["read_only"])
                self.assertFalse(v["bind"]["create_host_path"])
        env = {
            "PATH": os.environ["PATH"],
            **{"CML3_HOTEL_API_" + k: "fixture" for k in api["environment"]},
        }
        subprocess.run(
            ["docker", "compose", "-f", "-", "config", "-q"],
            input=raw,
            text=True,
            env=env,
            check=True,
        )

    def test_fail_closed(self):
        for key, bad in [("Name", "other"), ("RW", False)]:
            with self.subTest(key=key):
                original = self.mounts[-1][key]
                self.mounts[-1][key] = bad
                with self.assertRaises(ValueError):
                    self.model()
                self.mounts[-1][key] = original
        self.mounts.pop(0)
        with self.assertRaises(ValueError):
            self.model()

    def test_reject_drift(self):
        self.live["web"]["Image"] = "other"
        with self.assertRaises(ValueError):
            self.model()
