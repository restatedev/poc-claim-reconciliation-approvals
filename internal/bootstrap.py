import json
import time
import urllib.error
import urllib.request

ADMIN, INGRESS = "http://restate:9070", "http://restate:8080"


def post(url: str, body: dict | None = None) -> str:
    data, headers = None, {}
    if body is not None:
        data, headers = json.dumps(body).encode(), {"Content-Type": "application/json"}
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, headers, method="POST")) as resp:
            return resp.read().decode()
    except urllib.error.HTTPError as e:
        raise SystemExit(f"{url}: {e.code} {e.read().decode()}")


for attempt in range(60):
    try:
        post(f"{ADMIN}/deployments", {"uri": "http://service:9080", "force": True})
        print("registered deployment")
        break
    except OSError as e:
        print(f"waiting for restate/service: {e}")
        time.sleep(1)
else:
    raise SystemExit("could not register deployment")

# The feed starts one line of each kind right away, then one more every 30s.
print("feed", post(f"{INGRESS}/Feed/main/start"))
