import copy
import json
import unittest

from waterlab.common import digest
from waterlab.dispatch import TOOL_SPECS, validate_event

class PublicDispatchContractTests(unittest.TestCase):
    def event_for(self, tool_id):
        spec = TOOL_SPECS[tool_id]
        parameters = copy.deepcopy(spec["parameters"])
        if tool_id == "drainage.generated_rtc":
            parameters = {"generator_id": "GEN-SWMM-DRAINAGE-GRAPH", "generator_version": "0.1.0",
                          "seed": 4201, "branch_count": 3, "topology_mode": "balanced_merge",
                          "include_storage": True}
        request = {
            "scenario_ref": {"scenario_id": "PUBLIC-SYNTH-CONTRACT-TEST", "version": "0.1.0"},
            "scope": "synthetic_engineering_fixture",
            "execution_visibility": "public",
            "physical_requirements": copy.deepcopy(spec["physical"]),
            "duration_seconds": spec["duration_seconds"],
            "minimum_component_counts": copy.deepcopy(spec["minimum_supported_counts"]),
            "exchanges": copy.deepcopy(spec["exchanges"]),
        }
        if tool_id == "drainage.generated_rtc":
            request["generation_spec"] = copy.deepcopy(parameters)
            request["minimum_component_counts"] = {"rain_gage": 1, "subcatchment": 3,
                "junction": 5, "outfall": 1, "orifice": 1, "storage": 1}
        payload = {
            "schema_version": "1.0.0",
            "request_id": "0123456789abcdef0123456789abcdef",
            "request": request,
            "request_sha256": digest(request),
            "tool_id": tool_id,
            "parameters": parameters,
        }
        return {"inputs": {
            "request_id": payload["request_id"],
            "tool_id": tool_id,
            "payload_json": json.dumps(payload, separators=(",", ":")),
        }}

    def payload(self, event):
        return json.loads(event["inputs"]["payload_json"])

    def save_payload(self, event, payload):
        event["inputs"]["payload_json"] = json.dumps(payload, separators=(",", ":"))

    def test_every_allowlisted_tool_accepts_its_exact_contract(self):
        for tool_id in TOOL_SPECS:
            with self.subTest(tool_id=tool_id):
                validated = validate_event(self.event_for(tool_id))
                self.assertEqual(validated["payload"]["tool_id"], tool_id)

    def test_generated_drainage_rejects_out_of_range_topology_parameters(self):
        event = self.event_for("drainage.generated_rtc")
        payload = self.payload(event)
        payload["parameters"]["branch_count"] = 99
        payload["request"]["generation_spec"]["branch_count"] = 99
        payload["request_sha256"] = digest(payload["request"])
        self.save_payload(event, payload)
        with self.assertRaisesRegex(ValueError, "branch_count"):
            validate_event(event)

    def test_generated_drainage_requires_storage_when_scenario_requests_it(self):
        event = self.event_for("drainage.generated_rtc")
        payload = self.payload(event)
        payload["parameters"]["include_storage"] = False
        payload["request"]["generation_spec"]["include_storage"] = False
        payload["request_sha256"] = digest(payload["request"])
        self.save_payload(event, payload)
        with self.assertRaisesRegex(ValueError, "requires storage"):
            validate_event(event)

    def test_private_scenario_identifier_is_rejected(self):
        event = self.event_for("ef5.comb")
        payload = self.payload(event)
        payload["request"]["scenario_ref"]["scenario_id"] = "SCN-PRIVATE-ARTICLE-001"
        payload["request_sha256"] = digest(payload["request"])
        self.save_payload(event, payload)
        with self.assertRaises(ValueError):
            validate_event(event)

    def test_public_visibility_must_be_explicit(self):
        event = self.event_for("ef5.comb")
        payload = self.payload(event)
        payload["request"]["execution_visibility"] = "private"
        payload["request_sha256"] = digest(payload["request"])
        self.save_payload(event, payload)
        with self.assertRaises(ValueError):
            validate_event(event)

    def test_request_digest_detects_tampering(self):
        event = self.event_for("ef5.comb")
        payload = self.payload(event)
        payload["request"]["duration_seconds"] += 3600
        self.save_payload(event, payload)
        with self.assertRaises(ValueError):
            validate_event(event)

    def test_unknown_tool_is_rejected(self):
        event = self.event_for("ef5.comb")
        payload = self.payload(event)
        payload["tool_id"] = "waterlab.arbitrary_python"
        event["inputs"]["tool_id"] = payload["tool_id"]
        self.save_payload(event, payload)
        with self.assertRaises(ValueError):
            validate_event(event)

    def test_parameters_cannot_override_the_fixture(self):
        event = self.event_for("ef5.comb")
        payload = self.payload(event)
        payload["parameters"]["grid_rows"] = 999
        self.save_payload(event, payload)
        with self.assertRaises(ValueError):
            validate_event(event)

    def test_unknown_physical_process_is_rejected(self):
        event = self.event_for("ef5.comb")
        payload = self.payload(event)
        payload["request"]["physical_requirements"]["process_types"].append("floodplain_inundation")
        payload["request_sha256"] = digest(payload["request"])
        self.save_payload(event, payload)
        with self.assertRaises(ValueError):
            validate_event(event)

    def test_exchange_mismatch_is_rejected(self):
        event = self.event_for("coupling.gr4j_reservoir")
        payload = self.payload(event)
        payload["request"]["exchanges"][0]["interval_seconds"] = 3600
        payload["request_sha256"] = digest(payload["request"])
        self.save_payload(event, payload)
        with self.assertRaises(ValueError):
            validate_event(event)

    def test_wrong_event_metadata_is_rejected(self):
        event = self.event_for("ef5.comb")
        event["inputs"]["tool_id"] = "arbitrary_command"
        with self.assertRaises(ValueError):
            validate_event(event)

    def test_extra_payload_fields_are_rejected(self):
        event = self.event_for("ef5.comb")
        payload = self.payload(event)
        payload["shell_command"] = "do-not-run"
        self.save_payload(event, payload)
        with self.assertRaises(ValueError):
            validate_event(event)

if __name__ == "__main__":
    unittest.main()
