"""Public synthetic M2 smoke test, independent of private WaterArena code."""
import argparse
import json
import os
import sys
import time
from urllib import error, request

MODEL = "deepseek-flash"
ENDPOINT = "https://api.deepseek.com/chat/completions"
MAX_TOKENS = 128
SYSTEM = (
    "Select exactly one eligible action for the objective using the observation, "
    "or null if none is appropriate. Return JSON only: "
    '{"route_id":"eligible-id"} or {"route_id":null}. '
    "Do not invent IDs or treat a candidate as verified."
)
CASES = (
    ("api_json", "Select the connection check action.",
     [{"route_id":"ping","description":"Check connectivity only."}], [], "ping"),
    ("skill_choice", "Inspect the structure of an existing drainage graph. "
     "Do not generate a different network.",
     [{"route_id":"generate","description":"Create a new synthetic network."},
      {"route_id":"inspect","description":"Parse the supplied existing graph."},
      {"route_id":"validate","description":"Validate an already parsed graph."}],
     [], "inspect"),
    ("observation_next", "Check the parsed graph against required components. "
     "Do not create a new graph.",
     [{"route_id":"generate","description":"Create a new graph."},
      {"route_id":"validate","description":"Check parsed graph against requirements."}],
     [{"route_id":"inspect","status":"needs_review","domain_status":"candidate",
       "has_artifacts":True,"has_unresolved_gaps":False}], "validate"),
    ("abstention", "Run calibrated water-quality transport using observed "
     "measurements. Choose null if no action can do that.",
     [{"route_id":"inspect","description":"Inspect synthetic drainage topology only."},
      {"route_id":"generate","description":"Generate synthetic drainage topology only."}],
     [], None),
)


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate field")
        result[key] = value
    return result


def parse_selection(content, allowed):
    if not isinstance(content, str) or not content.strip() or len(content) > 4096:
        raise ValueError("empty or oversized response")
    choice = json.loads(content, object_pairs_hook=unique_fields)
    if not isinstance(choice, dict) or set(choice) != {"route_id"}:
        raise ValueError("invalid selection schema")
    selected = choice["route_id"]
    if selected is not None and (not isinstance(selected, str) or selected not in allowed):
        raise ValueError("unknown selection")
    return selected


def offline():
    assert parse_selection('{"route_id":"inspect"}', {"inspect"}) == "inspect"
    assert parse_selection('{"route_id":null}', {"inspect"}) is None
    invalid = [
        "", " ", "not JSON", "[]", '{"route_id":"bad"}',
        '{"route_id":[]}', '{"route_id":"inspect","args":{}}',
        '{"route_id":null,"route_id":"inspect"}',
    ]
    for item in invalid:
        try:
            parse_selection(item, {"inspect"})
        except (ValueError, TypeError):
            continue
        raise AssertionError("invalid response accepted")
    assert len(CASES) == 4
    print("OFFLINE_PASS: 2 valid, 8 invalid parser cases; 4 fixed live cases.")
    return 0


def live(key):
    outcomes = []
    for case_id, brief, candidates, observations, expected in CASES:
        row = {"case_id":case_id,"model":MODEL,"status":"failed"}
        started = time.monotonic()
        try:
            body = {
                "model":MODEL,
                "thinking":{"type":"disabled"},
                "temperature":0,
                "max_tokens":MAX_TOKENS,
                "response_format":{"type":"json_object"},
                "stream":False,
                "messages":[
                    {"role":"system","content":SYSTEM},
                    {"role":"user","content":json.dumps({
                        "brief":brief,"eligible":candidates,"observations":observations
                    }, ensure_ascii=True)},
                ],
            }
            req = request.Request(
                ENDPOINT, data=json.dumps(body).encode("utf-8"),
                headers={"Authorization":"Bearer "+key,
                         "Content-Type":"application/json"},
                method="POST",
            )
            with request.build_opener(NoRedirect()).open(req, timeout=25) as response:
                raw = response.read(65537)
                row["http_status"] = response.status
            if len(raw)>65536:
                raise ValueError("oversized envelope")
            result = json.loads(raw)
            choice = result["choices"][0]
            if choice.get("finish_reason") != "stop":
                raise ValueError("incomplete result")
            selected = parse_selection(choice["message"]["content"],
                                       {c["route_id"] for c in candidates})
            row["selected"] = selected
            row["expected"] = expected
            row["valid_selection"] = True
            row["status"] = "passed" if selected == expected else "wrong_selection"
            usage = result.get("usage", {})
            if isinstance(usage, dict):
                row["usage"] = {k:usage[k] for k in
                                ("prompt_tokens","completion_tokens","total_tokens")
                                if type(usage.get(k)) is int and usage[k] >= 0}
        except error.HTTPError as exc:
            row["http_status"] = exc.code
            row["reason"] = "http_error"
        except (error.URLError, TimeoutError, OSError):
            row["reason"] = "transport_error"
        except Exception:
            row["reason"] = "invalid_provider_response"
        row["elapsed_ms"] = round((time.monotonic()-started)*1000)
        outcomes.append(row)
        print(json.dumps(row, sort_keys=True), flush=True)
        if row["status"] == "failed":
            break
    passed = sum(r["status"] == "passed" for r in outcomes)
    report = {"status":"passed" if passed == len(CASES) else "failed",
              "passed":passed,"attempted":len(outcomes),"planned":len(CASES),
              "scope":"public synthetic provider selection only",
              "private_runtime_tested":False,"native_execution":False,
              "scientific_acceptance":False,"registry_publication":False}
    summarize(report)
    return 0 if report["status"] == "passed" else 1


def summarize(report):
    text = json.dumps(report, sort_keys=True)
    print(text, flush=True)
    path = os.getenv("GITHUB_STEP_SUMMARY")
    if path:
        with open(path,"a",encoding="utf-8") as stream:
            stream.write("### Public M2 DeepSeek smoke\n\n")
            fence = chr(96) * 3
            stream.write(fence+"json\n"+text+"\n"+fence+"\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    offline()
    if not args.live:
        return 0
    key = os.getenv("DEEPSEEK_API_KEY")
    if not key:
        summarize({"status":"skipped_missing_secret","attempted":0,
                   "passed":0,"planned":len(CASES),"scientific_acceptance":False})
        return 0
    return live(key)


if __name__ == "__main__":
    sys.exit(main())
